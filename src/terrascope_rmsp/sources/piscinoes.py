"""The detention reservoirs ("piscinões") of the city of São Paulo (geosampa_piscinoes), on the
GRANDE SP tab (#45).

GeoSampa's WFS layer `geoportal:reservatorio_amortecimento` holds them: 72 polygons on
28/12/2026, each with its name, code, volume, stream, basin, subprefeitura, who runs it (the City
or the State), whether it is monitored in real time, and the day of the last update (2026-07-01
for all). Urban drainage is part of basic sanitation in Brazilian law (Lei 11.445/2007, art. 3,
I, d), so the reservoirs sit with Sabesp's layers.

The file is read once and looked at again every 30 days; the last good copy stays when GeoSampa
fails. The layer is off when the tab opens (its own switch on its legend line). Each reservoir is
drawn as its outline and, from MARK_MIN_ZOOM on, a mark at a point inside it, with its name from
LABEL_MIN_ZOOM on. Clicking a mark, a name or the inside of a reservoir shows its fields.
GeoSampa's licence (CC BY-SA 4.0) is credited while the reservoirs are drawn.
"""

from __future__ import annotations

import json
import math
import time

from terrascope.api import CLICK_RADIUS, LayerRender, Marker, View, format_number

from terrascope_rmsp import store
from terrascope_rmsp._i18n import _
from terrascope_rmsp.sources.cge import _label_point
from terrascope_rmsp.sources.sabesp import _inside
from terrascope_br_core.base import SourceLayer, key
from terrascope_br_core.geo import Ring, draw_outlines, view_key
from terrascope_br_core.net import SourceError, get

WFS_URL = ("https://wfs.geosampa.prefeitura.sp.gov.br/geoserver/geoportal/wfs?service=WFS&version=2.0.0"
           "&request=GetFeature&typeNames=geoportal:reservatorio_amortecimento"
           "&outputFormat=application/json&srsName=EPSG:4326")
CHECK_SECONDS = 30 * 24 * 3600
STALE_SECONDS = 90 * 24 * 3600
TIMEOUT = 60.0
COLOR = "#35c3e8"
MARK = "■"
MARK_MIN_ZOOM = 128.0      # at the tab's view (96) the 72 marks would crowd the city
LABEL_MIN_ZOOM = 1024.0    # a reservoir is a few hundred metres across


def _text(value) -> str:
    return " ".join(str(value).split()) if value not in (None, "") else ""


def _ring(points) -> list[list[float]] | None:
    if not isinstance(points, list):
        return None
    ring = []
    for point in points:
        if isinstance(point, list) and len(point) >= 2 and all(isinstance(v, (int, float)) for v in point[:2]):
            ring.append([round(float(point[0]), 6), round(float(point[1]), 6)])
    return ring if len(ring) >= 4 else None


def parse_reservoirs(body: bytes) -> list[dict]:
    """The reservoirs of the WFS answer (GeoJSON in EPSG:4326): their fields and outer rings. A
    feature without a usable ring is left out. Raises ValueError."""
    document = json.loads(body.decode("utf-8"))
    features = document.get("features") if isinstance(document, dict) else None
    if not isinstance(features, list):
        raise ValueError("no features in the answer")
    out = []
    for feature in features:
        if not isinstance(feature, dict):
            continue
        geometry = feature.get("geometry") or {}
        polygons = {"Polygon": [geometry.get("coordinates")],
                    "MultiPolygon": geometry.get("coordinates")}.get(geometry.get("type"), [])
        rings = [ring for polygon in polygons or [] if isinstance(polygon, list) and polygon
                 for ring in [_ring(polygon[0])] if ring]
        if not rings:
            continue
        properties = feature.get("properties") or {}
        volume = properties.get("qt_volume_metro")
        if not isinstance(volume, (int, float)):
            volume = properties.get("qt_volume_maximo_capacidade")
        out.append({
            "name": _text(properties.get("nm_reservatorio")),
            "code": _text(properties.get("cd_reservatorio")),
            "volume": float(volume) if isinstance(volume, (int, float)) else None,
            "stream": _text(properties.get("nm_corrego") or properties.get("nm_curso_dagua")),
            "basin": _text(properties.get("nm_bacia_hidrografica_principal")),
            "subprefeitura": _text(properties.get("nm_subprefeitura")),
            "managed_by": _text(properties.get("tx_gestao")),
            "real_time": _text(properties.get("tx_monitoramento_tempo_real")).lower() in ("sim", "s"),
            "built": _text(properties.get("an_construcao")),
            "updated": _text(properties.get("dt_atualizacao"))[:10],
            "rings": rings,
        })
    return out


def volume_text(volume: float | None) -> str:
    """"80.000 m³" in pt-BR, "80,000 m³" in English."""
    if volume is None:
        return _("N/A")
    digits = f"{round(volume):,}"
    if format_number(0.5, 1) == "0,5":
        digits = digits.replace(",", ".")
    return f"{digits}\u00a0m³"


def managed_by_text(value: str) -> str:
    return {"prefeitura": _("City of São Paulo"), "estado": _("State of São Paulo")}.get(value.lower(), value)


class DetentionReservoirsLayer(SourceLayer):
    # Sorted after the br_ layers by name, and before sabesp_mananciais (which names it in its
    # draw_after) and sabesp_pressao, so the three sanitation layers sit together.
    name = "geosampa_piscinoes"
    toggle_key = ""                              # the legend line switches it (every letter is taken)
    switch_action = "geosampa_piscinoes.toggle"
    source_name = _("Sanitation · detention reservoirs (GeoSampa)")
    info_title = _("DETENTION RESERVOIR")
    credit = ""   # named by credits() while drawn: the layer is off by default
    refresh_seconds = CHECK_SECONDS
    stale_after_seconds = STALE_SECONDS

    def __init__(self) -> None:
        super().__init__()
        self.shown = False                       # off when the tab opens
        self._generation = 0
        self._outline_key = None
        self._outline_lines: list[str] = []
        self._view: View | None = None

    # -- download and cache -----------------------------------------------------------
    def stamp_file(self):
        return store.path("geosampa", "piscinoes.json")

    def is_due(self) -> bool:
        return self.shown and super().is_due()

    def fetch(self) -> None:
        try:
            _status, body, _headers = get(WFS_URL, TIMEOUT, min_gap=1.0)
            reservoirs = parse_reservoirs(body)
        except (ValueError, UnicodeDecodeError) as error:
            raise SourceError(f"GeoSampa reservoirs: {error}") from error
        if not reservoirs:
            raise SourceError("GeoSampa reservoirs: no reservoir in the answer")
        store.write_bytes(self.stamp_file(), json.dumps(
            {"checked": time.time(), "reservoirs": reservoirs}, ensure_ascii=False).encode("utf-8"))

    def parse(self):
        try:
            document = json.loads((store.read_bytes(self.stamp_file()) or b"{}").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            document = {}
        if not isinstance(document, dict):
            document = {}
        reservoirs = []
        for index, raw in enumerate(document.get("reservoirs") or []):
            rings = [Ring(points) for points in raw.get("rings") or [] if len(points) >= 4]
            if not rings:
                continue
            lon, lat = _label_point(rings)
            reservoirs.append(dict(raw, id=f"piscinao-{index}", rings=rings, lon=lon, lat=lat))
        selected = self.selected
        if isinstance(selected, dict) and selected.get("code"):
            self.selected = next((reservoir for reservoir in reservoirs
                                  if reservoir["code"] == selected["code"]), None)
        self._generation += 1
        checked = document.get("checked")
        return reservoirs, float(checked) if isinstance(checked, (int, float)) else None

    def clear(self) -> None:
        super().clear()
        self._outline_key = None
        self._outline_lines = []

    # -- drawing --------------------------------------------------------------------------
    def build(self, view: View) -> LayerRender:
        self._view = view
        reservoirs = [item for item in self.items if any(ring.touches(view) for ring in item["rings"])]
        if not reservoirs:
            return LayerRender(None, COLOR)
        outline_key = (view_key(view), self._generation)
        if outline_key != self._outline_key:
            self._outline_lines = draw_outlines([ring for item in reservoirs for ring in item["rings"]], view)
            self._outline_key = outline_key
        return LayerRender(self._outline_lines, COLOR, markers=self._marks(view, reservoirs))

    def _marks(self, view: View, reservoirs: list[dict]) -> list[Marker]:
        if view.zoom < MARK_MIN_ZOOM:
            return []
        markers = []
        for item in reservoirs:
            cell = view.to_cell(item["lon"], item["lat"])
            if cell is None:
                continue
            selected = isinstance(self.selected, dict) and self.selected.get("id") == item["id"]
            markers.append(Marker(cell[0], cell[1], COLOR, glyph=MARK, item=item, selected=selected))
            if (view.zoom >= LABEL_MIN_ZOOM or selected) and item["name"]:
                markers.append(Marker(cell[0] + 2, cell[1], COLOR, label=item["name"], item=item,
                                      selected=selected))
        return markers

    def hit_test_all(self, x: int, y: int, radius: float | None = None):
        """A click on a reservoir's mark or name, or inside it, selects it."""
        if radius is None:
            radius = CLICK_RADIUS
        hits = []
        for marker in self.last_markers:
            if marker.item is None:
                continue
            span = len(marker.label) if marker.label else 1
            dx = max(marker.x - x, 0, x - (marker.x + span - 1))
            distance = math.hypot(dx, marker.y - y)
            if distance <= radius:
                hits.append((distance, marker.item))
        if hits:
            return sorted(hits, key=lambda hit: hit[0])[:1]
        view = self._view
        if view is None or not self.drawn:
            return []
        lon = view.origin_lon + (x + 0.5) * view.lon_span / view.width
        lat = view.origin_lat - (y + 0.5) * view.lat_span / view.height
        for item in self.items:
            inside = False
            for ring in item["rings"]:
                if ring.min_lon <= lon <= ring.max_lon and ring.min_lat <= lat <= ring.max_lat:
                    inside ^= _inside(lon, lat, ring.points)
            if inside:
                return [(radius, item)]
        return []

    def credits(self) -> list[str]:
        if not (self.enabled and self.shown and self.drawn):
            return []
        return [_("GeoSampa (CC BY-SA 4.0), City of São Paulo")]

    # -- legend and info box -------------------------------------------------------------
    def legend_key(self):
        return key((COLOR, _("detention reservoir")))

    def info_rows(self) -> list[tuple[str, str]]:
        item = self.selected
        if not item:
            return []
        rows = [(_("RESERVOIR"), item["name"] or _("N/A"))]
        if item.get("code"):
            rows.append((_("CODE"), item["code"]))
        rows.append((_("VOLUME"), volume_text(item.get("volume"))))
        if item.get("stream"):
            rows.append((_("STREAM"), item["stream"]))
        if item.get("basin"):
            rows.append((_("BASIN"), item["basin"]))
        if item.get("subprefeitura"):
            rows.append((_("REGION"), item["subprefeitura"]))
        if item.get("managed_by"):
            rows.append((_("RUN BY"), managed_by_text(item["managed_by"])))
        rows.append((_("REAL TIME"), _("monitored") if item.get("real_time") else _("not monitored")))
        if item.get("built"):
            rows.append((_("BUILT"), item["built"]))
        if item.get("updated"):
            rows.append((_("UPDATED"), item["updated"]))
        rows.append((_("SOURCE"), "GeoSampa"))
        return rows
