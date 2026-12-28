"""Sabesp's water supply sectors under pressure reduction (sabesp_pressao), on the GRANDE SP tab.

ARSESP Deliberation 1.864 (13/11/2026) lets Sabesp keep special operating conditions in
supply sectors with limited infrastructure. Sabesp's page on it
(https://www.sabesp.com.br/a-sabesp/reducao-pressao) maps the sectors: "Cada polígono colorido
é um setor de abastecimento da RMSP sujeito ao regime da Deliberação 1.864". The map loads
static files with no key, and this layer reads two of them:

- GDN_Setores.kmz: the sectors (208 on 02/12/2026), one placemark each, with the sector's name,
  its regional and its operation ("6 horas - Redução de pressão das 22h às 4h") in a table in
  the description. Its text is correct UTF-8; the GeoJSON beside it has U+FFFD in place of every
  accented letter, so it is not used.
- GDN_Setores_legend.json: the colour of each operation, as the page draws it.

The KMZ is read in the download (a worker thread) into a small JSON file in the cache, with the
rings thinned (THIN_DEGREES): about 119 thousand vertices in all. The layer looks for a newer
file once a day (If-Modified-Since), keeps the last good copy when the site fails, and says
"no sectors under special operation" when the file is gone (404) or holds no sector: the
regime is temporary.

The layer is off when the tab opens (its own switch on its legend line, like the road
network). It draws nothing, and downloads nothing, while it is off. Each sector is tinted
with its operation's colour, with its outline in grey, and named from LABEL_MIN_ZOOM on.
Clicking a sector shows its name, regional and pressure reduction hours.
"""

from __future__ import annotations

import io
import json
import math
import re
import time
import zipfile
from email.utils import parsedate_to_datetime

import numpy as np

from terrascope.api import CFG, CLICK_RADIUS, LayerRender, Marker, SidebarLine, View

from terrascope_rmsp import store
from terrascope_rmsp._i18n import _
from terrascope_rmsp.sources.cge import _label_point, thin, title_case
from terrascope_br_core.base import SourceLayer, key
from terrascope_br_core.geo import Ring, draw_outlines, view_key
from terrascope_br_core.net import SourceError, get
from terrascope_br_core.sources import inmet

KMZ_URL = "https://www.sabesp.com.br/assets/maps/GDN_Setores.kmz"
LEGEND_URL = "https://www.sabesp.com.br/assets/maps/GDN_Setores_legend.json"
PAGE_URL = "https://www.sabesp.com.br/a-sabesp/reducao-pressao"
CHECK_SECONDS = 24 * 3600            # a newer file is looked for once a day
STALE_SECONDS = 7 * 24 * 3600        # the legend says "no update since" past a week without a check
DOWNLOAD_TIMEOUT = 60.0
# About 22 m: a point closer than this to the last kept one is dropped. Measured on the file of
# 24/12/2026: 118,903 vertices in, 76,915 out (2.0 MB of JSON in the cache, 3.1 MB unthinned);
# at the tab's deepest zoom (4096) one braille dot is about 17 m, so an outline moves by about a dot.
THIN_DEGREES = 0.0002
OUTLINE_COLOR = "#8c98a4"            # the CGE subprefeituras' outline grey
LABEL_COLOR = "#c9d1d9"
LABEL_MIN_ZOOM = 512.0               # the 208 sectors are about 4 cells wide at 256: room for names from here
# The operations on 02/12/2026, by hours of reduced pressure (the number the operation text starts
# with), with the colour of GDN_Setores_legend.json: used when that file cannot be read.
COLOURS = {0: "#d8e2a5", 4: "#8ac9bc", 6: "#329ccf", 8: "#16379d"}
UNKNOWN_COLOUR = "#9aa5b1"
_HOURS = re.compile(r"^\s*(\d+)\s*hora", re.I)
_CLOCK = re.compile(r"(\d{1,2})\s*h\b")
_FIELD = r"<td>\s*{label}\s*</td>\s*<td>(.*?)</td>"
# The KML is read with patterns, not an XML parser: Sabesp's file uses an xsi: prefix it never
# declares, which a strict parser rejects.
_PLACEMARK = re.compile(r"<Placemark\b.*?</Placemark>", re.S)
_COORDINATES = re.compile(r"<coordinates>(.*?)</coordinates>", re.S)
_NAME = re.compile(r"<name>(.*?)</name>", re.S)


def operation_hours(operation: str) -> int | None:
    """Hours of reduced pressure an operation names ("6 horas - Redução ..." -> 6), or None."""
    found = _HOURS.match(operation or "")
    return int(found.group(1)) if found else None


def operation_window(operation: str) -> tuple[int, int] | None:
    """(start, end) hour of the reduction an operation names ("... das 22h às 4h" -> (22, 4)),
    or None when it names no window ("0 horas - Sem redução de Pressão")."""
    clocks = [int(value) for value in _CLOCK.findall(operation or "")]
    return (clocks[0], clocks[1]) if len(clocks) >= 2 else None


def schedule_text(hours: int | None, window: tuple[int, int] | None) -> str:
    """What the legend and the info box say of an operation: "22h–4h (6 h)", or "no reduction"."""
    if not hours:
        return _("no reduction")
    if window is None:
        return _("%d h a day") % hours
    return f"{window[0]}h–{window[1]}h ({hours}\u00a0h)"


def parse_legend(body: bytes) -> dict[int, str]:
    """Colour of each operation (by its hours) in GDN_Setores_legend.json. Raises ValueError."""
    entries = json.loads(body.decode("utf-8"))
    if not isinstance(entries, list):
        raise ValueError("the legend is not a list")
    colours = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        hours = operation_hours(str(entry.get("operacao") or ""))
        fill = str(entry.get("fill") or "")
        if hours is not None and re.fullmatch(r"#[0-9a-fA-F]{6}", fill):
            colours[hours] = fill.lower()
    return colours


def _field(description: str, label: str) -> str:
    found = re.search(_FIELD.format(label=label), description, re.S | re.I)
    return " ".join(found.group(1).split()) if found else ""


def _rings(placemark: str) -> list[list[list[float]]]:
    """The outer rings of a placemark's polygons, thinned. Sabesp's sectors have no holes."""
    rings = []
    for coordinates in _COORDINATES.findall(placemark):
        points = []
        for triple in coordinates.split():
            parts = triple.split(",")
            if len(parts) >= 2:
                points.append([round(float(parts[0]), 6), round(float(parts[1]), 6)])
        if len(points) >= 4:
            rings.append(thin(points, THIN_DEGREES))
    return rings


def _placemark_name(placemark: str) -> str:
    found = _NAME.search(placemark)
    return " ".join(found.group(1).split()) if found else ""


def parse_kmz(body: bytes) -> list[dict]:
    """The sectors of GDN_Setores.kmz: name, regional, operation hours and window, and rings.
    A placemark without a usable ring is left out. Raises ValueError for a file that is not a
    KMZ with a KML inside."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(body))
        name = next((entry for entry in archive.namelist() if entry.lower().endswith(".kml")), None)
        if name is None:
            raise ValueError("no KML in the KMZ")
        document = archive.read(name).decode("utf-8")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as error:
        raise ValueError(f"not a readable KMZ: {error}") from error
    sectors = []
    for placemark in _PLACEMARK.findall(document):
        description = placemark
        rings = _rings(placemark)
        if not rings:
            continue
        operation = _field(description, "Opera\u00e7\u00e3o")
        sectors.append({
            "name": _field(description, "Nome do Setor de Abastecimento") or _placemark_name(placemark),
            "regional": _field(description, "Regional"),
            "hours": operation_hours(operation),
            "window": operation_window(operation),
            "rings": rings,
        })
    return sectors


def _http_time(value: str | None) -> float | None:
    try:
        return parsedate_to_datetime(value).timestamp() if value else None
    except (TypeError, ValueError):
        return None


def _header(headers: dict, name: str) -> str | None:
    return next((value for key_, value in (headers or {}).items() if key_.lower() == name), None)


def _inside(lon: float, lat: float, points: np.ndarray) -> bool:
    """Whether (lon, lat) is inside a ring, by the even-odd rule."""
    xa, ya = points[:, 0], points[:, 1]
    xb, yb = np.roll(xa, -1), np.roll(ya, -1)
    crosses = (ya > lat) != (yb > lat)
    with np.errstate(divide="ignore", invalid="ignore"):
        x_at = (xb - xa) * (lat - ya) / (yb - ya) + xa
    return bool(np.count_nonzero(crosses & (lon < x_at)) % 2)


class SabespSectorsLayer(SourceLayer):
    # Drawn under the INMET warnings (#43), the radar and the CGE regions, which name it in their
    # draw_after; over the IBGE outlines, which come earlier by name (br_municipios).
    name = "sabesp_pressao"
    toggle_key = ""                              # the legend line switches it (every letter is taken)
    switch_action = "sabesp_pressao.toggle"
    source_name = _("Sanitation · pressure reduction (Sabesp)")   # the sanitation group (#45)
    info_title = _("SUPPLY SECTOR")
    credit = ""   # named by credits() while the sectors are drawn: the layer is off by default
    refresh_seconds = CHECK_SECONDS
    stale_after_seconds = STALE_SECONDS

    def __init__(self) -> None:
        super().__init__()
        self.shown = False                       # off when the tab opens
        self.gone = False                        # the file is gone or empty: no sector in the regime
        self._generation = 0
        self._outline_key = None
        self._outline_lines: list[str] = []
        self._fill_key = None
        self._fill: dict[tuple[int, int], str] = {}
        self._land_mask = None
        self._view: View | None = None

    # -- download and cache -----------------------------------------------------------
    def stamp_file(self):
        return store.path("sabesp", "setores.json")

    def is_due(self) -> bool:
        return self.shown and super().is_due()

    def _previous(self) -> dict:
        try:
            loaded = json.loads((store.read_bytes(self.stamp_file()) or b"{}").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def _write(self, document: dict) -> None:
        store.write_bytes(self.stamp_file(), json.dumps(document, ensure_ascii=False).encode("utf-8"))

    def fetch(self) -> None:
        previous = self._previous()
        since = previous.get("last_modified") if previous.get("sectors") else None
        try:
            status, body, headers = get(KMZ_URL, DOWNLOAD_TIMEOUT, min_gap=1.0, if_modified_since=since)
        except SourceError as error:
            if str(error) in ("HTTP 404", "HTTP 410"):
                # The regime ended and the file went with it: not an error.
                self._write({"checked": time.time(), "sectors": [], "gone": True})
                return
            raise   # 403 (a blocked network), 429, a timeout: the last copy stays
        if status == 304:
            previous["checked"] = time.time()   # the same file: its new age says it was checked
            self._write(previous)
            return
        try:
            sectors = parse_kmz(body)
        except ValueError as error:
            raise SourceError(f"Sabesp sectors: {error}") from error
        colours = {}
        try:
            _status, legend, _headers = get(LEGEND_URL, 30.0, min_gap=1.0)
            colours = parse_legend(legend)
        except (SourceError, ValueError, UnicodeDecodeError):
            pass   # the colours of COLOURS
        modified = _header(headers, "last-modified")
        self._write({"checked": time.time(), "last_modified": modified, "modified": _http_time(modified),
                     "colours": {str(hours): colour for hours, colour in colours.items()},
                     "sectors": sectors, "gone": not sectors})

    def parse(self):
        document = self._previous()
        if not document:
            self.gone = False
            return [], None
        colours = {int(hours): colour for hours, colour in (document.get("colours") or {}).items()
                   if str(hours).isdigit()}
        sectors = []
        for index, raw in enumerate(document.get("sectors") or []):
            rings = [Ring(points) for points in raw.get("rings") or [] if len(points) >= 4]
            if not rings:
                continue
            hours = raw.get("hours")
            window = tuple(raw["window"]) if raw.get("window") else None
            lon, lat = _label_point(rings)
            sectors.append({
                "id": f"sabesp-{index}", "name": title_case(str(raw.get("name") or "")),
                "regional": str(raw.get("regional") or ""), "hours": hours, "window": window,
                "color": colours.get(hours) or COLOURS.get(hours) or UNKNOWN_COLOUR,
                "rings": rings, "lon": lon, "lat": lat,
                "area": sum((ring.max_lon - ring.min_lon) * (ring.max_lat - ring.min_lat) for ring in rings),
                "severity": "", "event": "",   # what inmet.warning_cells reads
            })
        self.gone = bool(document.get("gone")) or not sectors
        selected = self.selected
        if isinstance(selected, dict) and selected.get("name"):
            self.selected = next((sector for sector in sectors if sector["name"] == selected["name"]), None)
        self._generation += 1
        checked = document.get("checked")
        return sectors, float(checked) if isinstance(checked, (int, float)) else None

    def clear(self) -> None:
        super().clear()
        self._outline_key = None
        self._outline_lines = []
        self._fill_key = None
        self._fill = {}

    # -- drawing --------------------------------------------------------------------------
    def render_with_land(self, view: View, land_mask, *extra) -> LayerRender:
        # The tint follows the land or water under each cell, as the INMET warnings' does.
        self._land_mask = land_mask
        try:
            return self.render(view)
        finally:
            self._land_mask = None

    def build(self, view: View) -> LayerRender:
        self._view = view
        sectors = [sector for sector in self.items if any(ring.touches(view) for ring in sector["rings"])]
        if not sectors:
            return LayerRender(None, OUTLINE_COLOR)
        outline_key = (view_key(view), self._generation)
        if outline_key != self._outline_key:
            self._outline_lines = draw_outlines([ring for sector in sectors for ring in sector["rings"]], view)
            self._outline_key = outline_key
        mask = self._land_mask
        land = None
        if mask is not None and view.zoom >= inmet.TINT_ZOOM:
            land = view.to_cell_coverage(mask) >= 0.5
        colours = (CFG["map"]["land_color"], CFG["map"]["water_color"], CFG["map"].get("transparent_blend_color"))
        fill_key = (outline_key, None if mask is None else hash(mask.tobytes()), colours)
        if fill_key != self._fill_key:
            # The outlines are braille lines, so the cells are tinted to the edge (edges=False).
            self._fill = inmet.warning_cells(sectors, view, land, None, edges=False)
            self._fill_key = fill_key
        return LayerRender(self._outline_lines, OUTLINE_COLOR, markers=self._labels(view, sectors),
                           bg_cells=self._fill)

    def _labels(self, view: View, sectors: list[dict]) -> list[Marker]:
        """Each sector's name from LABEL_MIN_ZOOM on, biggest sector first; a name that would
        touch another one is left out."""
        if view.zoom < LABEL_MIN_ZOOM:
            return []
        taken: set = set()
        markers = []
        for sector in sorted(sectors, key=lambda sector: -sector["area"]):
            cell = view.to_cell(sector["lon"], sector["lat"])
            if cell is None or not sector["name"]:
                continue
            x = cell[0] - len(sector["name"]) // 2
            span = {(x + dx, cell[1]) for dx in range(len(sector["name"]))}
            around = span | {(x - 1, cell[1]), (x + len(sector["name"]), cell[1])}
            if around & taken or x < 0 or x + len(sector["name"]) > view.width:
                continue
            taken |= span
            selected = self.selected is not None and self.selected.get("id") == sector["id"]
            markers.append(Marker(x, cell[1], LABEL_COLOR, label=sector["name"], item=sector, selected=selected))
        return markers

    def hit_test_all(self, x: int, y: int, radius: float | None = None):
        """A click on a sector's name, or anywhere inside the sector, selects it."""
        if radius is None:
            radius = CLICK_RADIUS
        hits = []
        for marker in self.last_markers:
            span = len(marker.label) if marker.label else 1
            dx = max(marker.x - x, 0, x - (marker.x + span - 1))
            distance = math.hypot(dx, marker.y - y)
            if distance <= radius and marker.item is not None:
                hits.append((distance, marker.item))
        if hits:
            return sorted(hits, key=lambda hit: hit[0])[:1]
        view = self._view
        if view is None or not self.drawn:
            return []
        lon = view.origin_lon + (x + 0.5) * view.lon_span / view.width
        lat = view.origin_lat - (y + 0.5) * view.lat_span / view.height
        for sector in self.items:
            inside = False
            for ring in sector["rings"]:
                if ring.min_lon <= lon <= ring.max_lon and ring.min_lat <= lat <= ring.max_lat:
                    inside ^= _inside(lon, lat, ring.points)
            if inside:
                return [(radius, sector)]   # after any marker of the other layers at the click
        return []

    def credits(self) -> list[str]:
        """Sabesp and the deliberation while the sectors are drawn."""
        if not (self.enabled and self.shown and self.drawn):
            return []
        return [_("Sectors: Sabesp (ARSESP Deliberation 1.864/2026)")]

    # -- legend and info box -------------------------------------------------------------
    def legend_lines(self) -> list[SidebarLine]:
        lines = super().legend_lines()
        if self.shown and self.gone and not super().has_problem():
            lines.append(SidebarLine(text=_("no sectors under special operation")))
        return lines

    def legend_key(self):
        seen: dict[int | None, tuple[str, str]] = {}
        for sector in sorted(self.items, key=lambda sector: sector["hours"] if sector["hours"] is not None else 99):
            seen.setdefault(sector["hours"], (sector["color"], schedule_text(sector["hours"], sector["window"])))
        return key(*seen.values())

    def info_rows(self) -> list[tuple[str, str]]:
        sector = self.selected
        if not sector:
            return []
        rows = [(_("SECTOR"), sector["name"])]
        if sector.get("regional"):
            rows.append((_("REGIONAL"), sector["regional"]))
        rows.append((_("PRESSURE"), schedule_text(sector["hours"], sector["window"])))
        checked = time.strftime("%d/%m %H:%M", time.localtime(self.data_time)) if self.data_time else _("N/A")
        rows.append((_("CHECKED"), checked))
        rows.append((_("SOURCE"), "Sabesp"))
        return rows
