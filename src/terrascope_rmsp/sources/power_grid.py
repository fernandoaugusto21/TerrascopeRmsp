"""The power grid of the Região Metropolitana de São Paulo (osm_energia), from OpenStreetMap, on the
GRANDE SP tab (#46).

The file is built ahead of time by packaging/roads/build_power.py, in the weekly job of the road
file, and published as an asset of the same roads-* release (format: power_format). The layer
downloads it the first time it is switched on, from the newest release that has it, keeps it in
the cache for a week before looking for a newer one, and works from the cache offline.

What is drawn: the lines of 88 kV and up, one colour per voltage class (power_format.CLASSES: 345
kV and up and 230 kV from zoom 16, 138 kV from 48, 88 kV from 96), rasterised like the road
network (roads.rasterize), a cell crossed by two classes showing the higher one; and the
substations as marks from MARK_MIN_ZOOM, with their names from LABEL_MIN_ZOOM. Clicking a
substation shows its name, operator, voltage and kind.

The layer is off when the tab opens (its own switch on its legend line). It draws nothing, and
downloads nothing, while it is off. It is drawn after the radar, the CGE regions and the INMET
warnings (draw_after), so a grid the user switches on is not hidden under their tints.
"""

from __future__ import annotations

import gzip
import math

import numpy as np

from terrascope.api import CLICK_RADIUS, LayerRender, Marker, SidebarLine, View, format_number

from terrascope_rmsp import power_format, roads_format, store
from terrascope_rmsp._i18n import N_, _
from terrascope_rmsp.sources import roads
from terrascope_br_core.base import SourceLayer, key
from terrascope_br_core.geo import view_key
from terrascope_br_core.net import SourceError, get

DOWNLOAD_TIMEOUT = 60.0
CHECK_SECONDS = 7 * 24 * 3600        # a newer file is looked for after a week
STALE_SECONDS = 45 * 24 * 3600       # the legend says "no update since" past this age of the data
FILE_NAME = power_format.ASSET_NAME
COLOURS = {
    "ehv": "#ff6b6b",
    "kv230": "#f5a623",
    "kv138": "#f2df5b",
    "kv88": "#7fd1c7",
}
LABELS = {
    "ehv": N_("345 kV and up"),
    "kv230": N_("230 kV"),
    "kv138": N_("138 kV"),
    "kv88": N_("88 kV"),
}
STATION_COLOUR = "#e6e6e6"
STATION_MARK = "◆"
MARK_MIN_ZOOM = 256.0                # about 400 substations: at the tab's view they would crowd it
LABEL_MIN_ZOOM = 1024.0
LEGEND_ROW = 3                       # entries per legend row
KINDS = {
    "transmission": N_("transmission"),
    "distribution": N_("distribution"),
    "transition": N_("transition (overhead to underground)"),
    "converter": N_("converter"),
    "compensation": N_("compensation"),
    "switching": N_("switching"),
}


def kv_text(kv: float | None) -> str:
    """345.0 -> "345 kV", 13.8 -> "13,8 kV" in pt-BR."""
    if kv is None:
        return _("N/A")
    digits = format_number(kv, 0 if float(kv).is_integer() else 1)
    return f"{digits}\u00a0kV"


def polylines_of(lines: list[dict]) -> roads_format.Polylines:
    """The lines of one class as the road network's Polylines (int32 at roads_format.SCALE)."""
    if not lines:
        return roads_format.Polylines(np.zeros((0, 2), dtype=np.int32), np.zeros(1, dtype=np.int32))
    arrays = [np.asarray(line["xy"], dtype=np.int64).reshape(-1, 2) for line in lines]
    factor = roads_format.SCALE // power_format.SCALE
    xy = (np.concatenate(arrays) * factor).astype(np.int32)
    offsets = np.concatenate(([0], np.cumsum([len(array) for array in arrays]))).astype(np.int32)
    return roads_format.Polylines(xy, offsets)


class PowerGridLayer(SourceLayer):
    # Drawn after the Enel outages (its tint under the lines) and the layers that tint the map.
    name = "osm_energia"
    draw_after = ("enel_falta_luz", "br_radar", "br_pmsp_cge", "br_inmet_alerts", "sabesp_pressao")
    toggle_key = ""                              # the legend line switches it (every letter is taken)
    switch_action = "osm_energia.toggle"
    source_name = _("Energy · power grid (OpenStreetMap)")
    info_title = _("SUBSTATION")
    credit = "OpenStreetMap"
    refresh_seconds = CHECK_SECONDS
    stale_after_seconds = STALE_SECONDS

    def __init__(self) -> None:
        super().__init__()
        self.shown = False                       # off when the tab opens
        self._prepared: dict[str, tuple] = {}
        self._stations: list[dict] = []
        self._frame_key = None
        self._render = LayerRender(None, STATION_COLOUR)

    # -- download and cache -------------------------------------------------------------
    def stamp_file(self):
        return store.path("energia", FILE_NAME)

    def is_due(self) -> bool:
        return self.shown and super().is_due()

    def fetch(self) -> None:
        file = self.stamp_file()
        age = store.age(file)
        if age is not None and age < CHECK_SECONDS:
            return
        _status, body, _headers = get(roads._latest_asset(power_format.ASSET_NAME), DOWNLOAD_TIMEOUT, min_gap=1.0)
        try:
            power_format.check(body)
        except ValueError as error:
            raise SourceError(f"power grid file unreadable: {error}") from error
        # get() has undone the asset's gzip (#65): the cache keeps the file as its name says.
        if body[:2] != power_format.GZIP_MAGIC:
            body = gzip.compress(body, mtime=0)
        store.write_bytes(file, body)

    def parse(self):
        data = store.read_bytes(self.stamp_file())
        if data is None:
            raise OSError("no power grid file in the cache")
        document = power_format.read(data)
        return document, float(document["built_epoch"])

    def reload(self) -> None:
        super().reload()
        document = self.items if isinstance(self.items, dict) else None
        self.items = []
        self._prepared = {}
        self._stations = []
        self._frame_key = None
        if document is None:
            return
        for name in power_format.CLASS_NAMES:
            chosen = [line for line in document["lines"] if line.get("class") == name]
            self._prepared[name] = roads.prepare_polylines(polylines_of(chosen))
        for index, station in enumerate(document["substations"]):
            self._stations.append(dict(station, id=f"se-{index}", lon=station["lon"] / power_format.SCALE,
                                       lat=station["lat"] / power_format.SCALE))
        selected = self.selected
        if isinstance(selected, dict):
            self.selected = next((station for station in self._stations
                                  if (station["name"], station["lon"], station["lat"])
                                  == (selected.get("name"), selected.get("lon"), selected.get("lat"))), None)

    def clear(self) -> None:
        super().clear()
        self._prepared = {}
        self._stations = []
        self._frame_key = None

    # -- drawing ------------------------------------------------------------------------
    def build(self, view: View) -> LayerRender:
        if not self._prepared:
            return LayerRender(None, STATION_COLOUR)
        frame_key = (view_key(view), id(self._prepared), self.selected.get("id") if isinstance(self.selected, dict) else None)
        if frame_key != self._frame_key:
            self._render = self._render_for(view)
            self._frame_key = frame_key
        return self._render

    def _render_for(self, view: View) -> LayerRender:
        taken = np.zeros((view.height, view.width), dtype=bool)
        layers = []
        for name in power_format.classes_at(view.zoom):   # top class first
            values = roads.rasterize(view, self._prepared[name])
            free = (values > 0) & ~taken
            if free.any():
                cells = np.where(free, 0x2800 + values, 0x2800)
                layers.append((["".join(map(chr, row)) for row in cells.tolist()], COLOURS[name]))
                taken |= free
        return LayerRender(None, STATION_COLOUR, line_layers=layers, markers=self._marks(view))

    def _marks(self, view: View) -> list[Marker]:
        selected_id = self.selected.get("id") if isinstance(self.selected, dict) else None
        if view.zoom < MARK_MIN_ZOOM and selected_id is None:
            return []
        markers, taken = [], set()
        for station in self._stations:
            selected = station["id"] == selected_id
            if view.zoom < MARK_MIN_ZOOM and not selected:
                continue
            cell = view.to_cell(station["lon"], station["lat"])
            if cell is None:
                continue
            markers.append(Marker(cell[0], cell[1], STATION_COLOUR, glyph=STATION_MARK, item=station,
                                  selected=selected))
            name = station["name"]
            if name and (view.zoom >= LABEL_MIN_ZOOM or selected):
                span = {(cell[0] + 2 + dx, cell[1]) for dx in range(len(name))}
                if selected or not span & taken:
                    taken |= span
                    markers.append(Marker(cell[0] + 2, cell[1], STATION_COLOUR, label=name, item=station,
                                          selected=selected))
        return markers

    def hit_test_all(self, x: int, y: int, radius: float | None = None):
        """A click on a substation's mark or name selects it; the lines have no items."""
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
        return sorted(hits, key=lambda hit: hit[0])[:1]

    # -- legend and info box -------------------------------------------------------------
    def legend_key(self):
        pairs = [(COLOURS[name], _(LABELS[name])) for name in power_format.CLASS_NAMES]
        return key(*pairs) + ((STATION_MARK, STATION_COLOUR, _("substation")),)

    def legend_lines(self) -> list[SidebarLine]:
        lines = super().legend_lines()
        if not self.key_in_legend():
            return lines
        items = self.legend_key()
        rows = [SidebarLine(text="", legend_items=items[start:start + LEGEND_ROW])
                for start in range(0, len(items), LEGEND_ROW)]
        return lines[:1] + rows

    def info_rows(self) -> list[tuple[str, str]]:
        station = self.selected
        if not station:
            return []
        rows = [(_("NAME"), station.get("name") or _("N/A"))]
        if station.get("operator"):
            rows.append((_("OPERATOR"), station["operator"]))
        rows.append((_("VOLTAGE"), kv_text(station.get("kv"))))
        kind = station.get("kind") or ""
        rows.append((_("KIND"), _(KINDS[kind]) if kind in KINDS else _("N/A")))
        rows.append((_("SOURCE"), "OpenStreetMap"))
        return rows
