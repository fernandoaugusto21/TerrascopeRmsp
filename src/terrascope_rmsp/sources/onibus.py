"""The bus corridors and terminals of Greater São Paulo (geosampa_onibus), on the GRANDE SP tab (#47).

GeoSampa's WFS layers `geoportal:corredor_onibus` (45 stretches on 30/12/2026) and
`geoportal:terminal_onibus` (50 points) hold them: the city's corridors (SPTrans) and the
metropolitan ones (EMTU, today under ARTESP), with the year, the length and whether each is running
or still planned; and the city, metropolitan and intercity terminals.

Both are read once and looked at again every 30 days; the last good copy stays when GeoSampa fails.
A corridor that is not running yet is grey. Terminals are marks from MARK_MIN_ZOOM, with names from
NAME_MIN_ZOOM. The rail network is drawn first and keeps its cells: a corridor passes under its lines, a
terminal at a station leaves the mark to the station, and its name goes on the row below the station's,
or above it (#88). A click on a terminal or a corridor shows its fields. The layer is off when the tab
opens; off, it draws and downloads nothing. GeoSampa's licence (CC BY-SA 4.0) is credited while drawn.
"""

from __future__ import annotations

import json
import time

import numpy as np

from terrascope.api import CLICK_RADIUS, InfoValue, LayerRender, View, format_number

from terrascope_rmsp import power_format, store
from terrascope_rmsp._i18n import _
from terrascope_rmsp.sources import network, power_grid, roads
from terrascope_br_core import drawn
from terrascope_br_core.base import SourceLayer, key
from terrascope_br_core.geo import view_key
from terrascope_br_core.net import SourceError, get

WFS_URL = ("https://wfs.geosampa.prefeitura.sp.gov.br/geoserver/geoportal/wfs?service=WFS&version=2.0.0"
           "&request=GetFeature&typeNames=geoportal:{layer}&outputFormat=application/json&srsName=EPSG:4326")
CORRIDORS_URL = WFS_URL.format(layer="corredor_onibus")
TERMINALS_URL = WFS_URL.format(layer="terminal_onibus")
CHECK_SECONDS = 30 * 24 * 3600
STALE_SECONDS = 90 * 24 * 3600
TIMEOUT = 60.0
CITY_COLOUR, METRO_COLOUR, PLANNED_COLOUR = "#ff6fb5", "#7ddc6b", "#7d8590"
TERMINAL_COLOUR = "#ffe9a8"
TERMINAL_MARK = "■"
MARK_MIN_ZOOM = 128.0
NAME_MIN_ZOOM = 512.0
RAIL = "osm_trilhos"


def _text(value) -> str:
    return " ".join(str(value).split()) if value not in (None, "") else ""


def _features(body: bytes) -> list[tuple[dict, dict]]:
    """[(properties, geometry)] of a WFS answer (GeoJSON in EPSG:4326). Raises ValueError."""
    document = json.loads(body.decode("utf-8"))
    features = document.get("features") if isinstance(document, dict) else None
    if not isinstance(features, list):
        raise ValueError("no features in the answer")
    return [(feature.get("properties") or {}, feature.get("geometry") or {})
            for feature in features if isinstance(feature, dict)]


def _point(value) -> list[float] | None:
    if isinstance(value, list) and len(value) >= 2 and all(isinstance(v, (int, float)) for v in value[:2]):
        return [round(float(value[0]), 6), round(float(value[1]), 6)]
    return None


def parse_corridors(body: bytes) -> list[dict]:
    """The corridors, the stretches of one name, owner and state together. Raises ValueError."""
    found: dict[tuple, dict] = {}
    for properties, geometry in _features(body):
        lines = {"LineString": [geometry.get("coordinates")],
                 "MultiLineString": geometry.get("coordinates")}.get(geometry.get("type")) or []
        paths = [[point for point in map(_point, line) if point] for line in lines if isinstance(line, list)]
        paths = [path for path in paths if len(path) >= 2]
        name = _text(properties.get("nm_corredor"))
        if not paths or not name:
            continue
        metro = _text(properties.get("nm_origem")).upper() == "EMTU"
        running = properties.get("cd_tipo_status_corredor_onibus") == 1
        note, length = _text(properties.get("tx_observacao")), properties.get("qt_quilometro")
        # The metropolitan stretches of one name are different works; the city's repeat one record.
        corridor = found.setdefault((name, metro, running, note if metro else ""), {
            "name": name, "metro": metro, "running": running, "note": note,
            "state": _text(properties.get("dc_tipo_status_corredor_onibus")),
            "year": _text(properties.get("an_corredor")),
            "km": float(length) if isinstance(length, (int, float)) else None,
            "updated": _text(properties.get("dt_atualizacao"))[:10], "paths": []})
        corridor["paths"] += paths
    return list(found.values())


def parse_terminals(body: bytes) -> list[dict]:
    """The terminals in operation, by name. Raises ValueError."""
    out = []
    for properties, geometry in _features(body):
        point = _point(geometry.get("coordinates")) if geometry.get("type") == "Point" else None
        name = _text(properties.get("nm_terminal"))
        if point is None or not name or _text(properties.get("tx_status_terminal")).casefold() != "em operação":
            continue
        address = _text(properties.get("tx_endereco_terminal"))
        out.append({"name": name, "kind": _text(properties.get("nm_tipo_terminal")).upper(),
                    "address": "" if address == name else address,
                    "updated": _text(properties.get("dt_atualizacao"))[:10], "lon": point[0], "lat": point[1]})
    return out


def kind_text(kind: str) -> str:
    return {"URBANO": _("city buses"), "EMTU": _("metropolitan buses"),
            "RODOVIARIO": _("intercity coaches")}.get(kind, kind)


class BusLayer(SourceLayer):
    name = "geosampa_onibus"
    draw_after = (RAIL,)                         # it reads what the rail network drew, and keeps clear of it
    toggle_key = ""                              # the legend line switches it, like its neighbours
    switch_action = "geosampa_onibus.toggle"
    source_name = _("Transport · bus corridors (GeoSampa)")
    credit = ""   # named by credits() while drawn: the layer is off by default
    refresh_seconds = CHECK_SECONDS
    stale_after_seconds = STALE_SECONDS

    def __init__(self) -> None:
        super().__init__()
        self.shown = False                       # off when the tab opens
        self._corridors: list[dict] = []
        self._terminals: list[dict] = []
        self._groups: list[tuple] = []
        self._frame_key = None
        self._rail: LayerRender | None = None    # what the rail network drew in the frame of _render
        self._render = LayerRender(None, CITY_COLOUR)
        self._owners: np.ndarray | None = None

    @property
    def info_title(self) -> str:
        return _("BUS TERMINAL") if isinstance(self.selected, dict) and "kind" in self.selected else _("BUS CORRIDOR")

    # -- download and cache -------------------------------------------------------------
    def stamp_file(self):
        return store.path("geosampa", "onibus.json")

    def is_due(self) -> bool:
        return self.shown and super().is_due()

    def fetch(self) -> None:
        try:
            _status, body, _headers = get(CORRIDORS_URL, TIMEOUT, min_gap=1.0)
            corridors = parse_corridors(body)
            _status, body, _headers = get(TERMINALS_URL, TIMEOUT, min_gap=1.0)
            terminals = parse_terminals(body)
        except (ValueError, UnicodeDecodeError) as error:
            raise SourceError(f"GeoSampa buses: {error}") from error
        if not corridors or not terminals:
            raise SourceError("GeoSampa buses: no corridor or terminal in the answer")
        store.write_bytes(self.stamp_file(), json.dumps(
            {"checked": time.time(), "corridors": corridors, "terminals": terminals},
            ensure_ascii=False).encode("utf-8"))

    def parse(self):
        data = store.read_bytes(self.stamp_file())
        if data is None:
            raise OSError("no bus file in the cache")
        document = json.loads(data.decode("utf-8"))
        return document, float(document["checked"])

    def reload(self) -> None:
        super().reload()
        document = self.items if isinstance(self.items, dict) else {}
        self.items, self._groups, self._frame_key = [], [], None
        # The running corridors first: they win the cells they share with a planned one.
        self._corridors = [dict(corridor, key=f"corridor-{index}") for index, corridor in enumerate(
            sorted(document.get("corridors") or [], key=lambda corridor: not corridor["running"]))]
        self._terminals = [dict(terminal, key=f"terminal-{index}")
                           for index, terminal in enumerate(document.get("terminals") or [])]
        for corridor in self._corridors:
            paths = [{"xy": np.rint(np.asarray(path) * power_format.SCALE).astype(np.int64).ravel()}
                     for path in corridor["paths"]]
            self._groups.append((corridor["key"], roads.prepare_polylines(power_grid.polylines_of(paths)),
                                 self.colour(corridor)))
        if isinstance(self.selected, dict):
            self.selected = next((item for item in self._corridors + self._terminals if
                                  (item["name"], item.get("note")) == (self.selected["name"], self.selected.get("note"))),
                                 None)

    def clear(self) -> None:
        super().clear()
        self._corridors, self._terminals, self._groups = [], [], []
        self._frame_key = self._owners = None

    # -- drawing ------------------------------------------------------------------------
    @staticmethod
    def colour(corridor: dict) -> str:
        if not corridor["running"]:
            return PLANNED_COLOUR
        return METRO_COLOUR if corridor["metro"] else CITY_COLOUR

    def build(self, view: View) -> LayerRender:
        if not self._groups:
            self._owners = None
            return LayerRender(None, CITY_COLOUR)
        selected = self.selected.get("key") if isinstance(self.selected, dict) else None
        frame_key = (view_key(view), id(self._groups), selected)
        rail = drawn.render_of(RAIL, view)
        if frame_key != self._frame_key or rail is not self._rail:
            layers, self._owners = network.draw_groups(view, self._groups, network.line_mask(view, rail))
            terminal = selected if selected and selected.startswith("terminal-") else None
            markers = network.place_marks(view, self._terminals, TERMINAL_COLOUR, TERMINAL_MARK, MARK_MIN_ZOOM,
                                          NAME_MIN_ZOOM, terminal, network.marker_cells(rail))
            stations = {(marker.x, marker.y) for marker in (rail.markers if rail else ()) if not marker.label}
            markers = [marker for marker in markers
                       if marker.label or marker.selected or (marker.x, marker.y) not in stations]
            self._render = LayerRender(None, CITY_COLOUR, line_layers=layers, markers=markers)
            self._frame_key, self._rail = frame_key, rail
        return self._render

    def hit_test_all(self, x: int, y: int, radius: float | None = None):
        """A click selects the terminal at the cell, by its mark or name, else the corridor."""
        radius = CLICK_RADIUS if radius is None else radius
        if not self.drawn:
            return []
        hit = network.mark_at(self.last_markers, x, y, radius)
        if hit is not None:
            return [hit]
        near = network.group_at(self._owners, x, y, min(radius, 1.0))
        return [] if near is None else [(near[0], self._corridors[near[1]])]

    def credits(self) -> list[str]:
        if not (self.enabled and self.shown and self.drawn):
            return []
        return [_("GeoSampa (CC BY-SA 4.0), City of São Paulo")]

    # -- legend and info box -------------------------------------------------------------
    def legend_key(self):
        return key((CITY_COLOUR, _("city")), (METRO_COLOUR, _("metropolitan")), (PLANNED_COLOUR, _("planned")),
                   (TERMINAL_COLOUR, _("terminal")))

    def info_rows(self) -> list[tuple[str, str]]:
        item = self.selected
        if not item:
            return []
        rows = [(_("NAME"), item["name"])]
        if "kind" in item:
            rows.append((_("KIND"), kind_text(item["kind"]) or _("N/A")))
            if item["address"]:
                rows.append((_("ADDRESS"), item["address"]))
        else:
            rows.append((_("RUN BY"), "EMTU/ARTESP" if item["metro"] else "SPTrans"))
            rows.append((_("SITUATION"), InfoValue(item["state"] or _("N/A"), self.colour(item))))
            if item["year"]:
                rows.append((_("YEAR"), item["year"]))
            if item["km"]:                      # 0 in the stretches GeoSampa gives no length for
                rows.append((_("LENGTH"), f"{format_number(item['km'], 1)}\u00a0km"))
            if item["note"]:
                rows.append((_("DETAIL"), item["note"]))
        if item["updated"]:
            rows.append((_("UPDATED"), item["updated"]))
        return rows + [(_("SOURCE"), "GeoSampa")]
