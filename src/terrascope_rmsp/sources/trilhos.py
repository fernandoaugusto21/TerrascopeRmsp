"""The rail network of Greater São Paulo (osm_trilhos), on the GRANDE SP tab (#47): the lines and
stations of the metro and the metropolitan trains, and the situation of the lines the Metrô reports.

The network is a file built ahead of time from OpenStreetMap by packaging/roads/build_rail.py, in the
weekly job of the road file, and published in the same roads-* release (format: rail_format). It is
looked for once a week and kept for offline use. Each line has its own colour (rail_format.LINES).

The situation comes from the Metrô's own page (STATUS_URL, no key), which lists the lines 1 to 5, 15
and 17, the ones of its concessionaires included: the name of the situation, a colour and a text. It is
asked every five minutes while the layer is on. A reading over STATUS_MAX_AGE old is not shown. The
other lines have no open source: ARTESP's page and API turn programs away, the terms of Trivia Trens
forbid automated reading, and the Direto dos Trens API needs a token of each user. Their box says so.

Stations are marks from MARK_MIN_ZOOM, with names from NAME_MIN_ZOOM. A click on a station shows its
lines and their situation; one on a line shows its operator and situation. A line in trouble also has a
row in the legend. The layer is off when the tab opens; off, it draws and downloads nothing.
"""

from __future__ import annotations

import gzip
import html
import json
import re
import time

import numpy as np

from terrascope.api import CLICK_RADIUS, InfoValue, LayerRender, SidebarLine, View

from terrascope_rmsp import rail_format, store
from terrascope_rmsp._i18n import _
from terrascope_rmsp.sources import network, power_grid, roads
from terrascope_br_core.base import SourceLayer
from terrascope_br_core.geo import view_key
from terrascope_br_core.net import SourceError, get

STATUS_URL = "https://www.metro.sp.gov.br/wp-content/themes/metrosp/direto-metro.php"
STATUS_LINES = ("1", "2", "3", "4", "5", "15", "17")   # the lines of that page
STATUS_SECONDS = 300
STATUS_MAX_AGE = 1800.0              # an older reading says nothing about now
STATUS_TIMEOUT = 30.0
NETWORK_SECONDS = 7 * 24 * 3600      # a newer file is looked for after a week
NETWORK_TIMEOUT = 60.0
STALE_SECONDS = 45 * 24 * 3600       # the legend says "no update since" past this age of the network
LINES = {code: (name, colour, operator) for code, name, colour, operator in rail_format.LINES}
STATION_COLOUR = "#f2f2f2"
STATION_MARK = "●"
MARK_MIN_ZOOM = 128.0                # 190 stations: at the tab's view (96) they would hide the lines
NAME_MIN_ZOOM = 512.0
LEGEND_ROW = 8                       # line numbers per legend row
TROUBLE_ROWS = 3                     # lines in trouble named in the legend, then "+N more"
UNKNOWN_COLOUR = "#9aa5b1"
NORMAL, CLOSED = "normal", "closed"
NORMAL_COLOUR, TROUBLE_COLOUR = "#34c759", "#ffd60a"

_ROW = re.compile(r'<li class="linha\b.*?</li>', re.S)
_NUMBER = re.compile(r'class="linha-numero"[^>]*>\s*(\d+)\s*<')
_SITUATION = re.compile(r'class="linha-situacao"[^>]*>([^<]*)<')
_COLOUR = re.compile(r'class="linha-situacao-icon"[^>]*background-color:\s*(#[0-9A-Fa-f]{6})')
_DETAIL = re.compile(r'class="linha-info\b.*?"\s+title="\[[^\]]*\]\s*([^"]*)"', re.S)
_UPDATED = re.compile(r"\s*\(atualizado em (\d{2}/\d{2})/\d{4} (\d{2}:\d{2})(?::\d{2})?\)\s*$")


def _clean(text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(text)).split())


def situation_kind(text: str) -> str:
    """NORMAL, CLOSED (out of its hours, not a fault) or "" for a situation to call attention to."""
    folded = text.casefold()
    if "normal" in folded or "transitória" in folded:   # line 17's own hours, not a fault
        return NORMAL
    return CLOSED if "encerrada" in folded else ""


def parse_status(body: bytes) -> dict[str, dict]:
    """{code: {"text", "colour", "detail", "updated"}} of the Metrô's page. Raises ValueError when it
    has no line, which is what a new look of the page gives."""
    lines = {}
    for row in _ROW.findall(body.decode("utf-8")):
        number, situation = _NUMBER.search(row), _SITUATION.search(row)
        if not number or not situation or number.group(1) not in LINES or not _clean(situation.group(1)):
            continue
        colour, detail = _COLOUR.search(row), _DETAIL.search(row)
        text, note, updated = _clean(situation.group(1)), _clean(detail.group(1)) if detail else "", ""
        found = _UPDATED.search(note)
        if found:
            note, updated = note[:found.start()].strip(), f"{found.group(1)} {found.group(2)}"
        kind = situation_kind(text)
        # The page's own colour, but for the two whose tone there is too dark or too bright on the map.
        shown = {NORMAL: NORMAL_COLOUR, CLOSED: UNKNOWN_COLOUR}.get(kind)
        lines[number.group(1)] = {
            "text": text, "kind": kind, "colour": shown or (colour.group(1).lower() if colour else TROUBLE_COLOUR),
            "detail": "" if situation_kind(note) == NORMAL and kind == NORMAL and len(note) < 25 else note,
            "updated": updated}
    if not lines:
        raise ValueError("no line in the page")
    return lines


def line_title(code: str) -> str:
    """"7 Rubi"; the name alone for a service without a number."""
    return f"{code} {LINES[code][0]}" if code.isdigit() else LINES[code][0]


class RailLayer(SourceLayer):
    name = "osm_trilhos"
    draw_after = ("osm_energia",)                # over the tints; the bus layer comes after and keeps clear of it
    toggle_key = ""                              # the legend line switches it, like its neighbours
    switch_action = "osm_trilhos.toggle"
    source_name = _("Transport · metro and trains (OpenStreetMap)")
    credit = "OpenStreetMap"
    refresh_seconds = STATUS_SECONDS
    stale_after_seconds = STALE_SECONDS

    def __init__(self) -> None:
        super().__init__()
        self.shown = False                       # off when the tab opens
        self._lines: list[dict] = []
        self._stations: list[dict] = []
        self._prepared: dict[str, tuple] = {}
        self._status: dict[str, dict] = {}
        self._status_time = 0.0
        self._frame_key = None
        self._render = LayerRender(None, STATION_COLOUR)
        self._owners: np.ndarray | None = None
        self._drawn_codes: list[str] = []

    @property
    def info_title(self) -> str:
        return _("STATION") if isinstance(self.selected, dict) and "lines" in self.selected else _("LINE")

    # -- download and cache -------------------------------------------------------------
    def stamp_file(self):
        return store.path("trilhos", "situacao.json")

    def network_file(self):
        return store.path("trilhos", rail_format.ASSET_NAME)

    def is_due(self) -> bool:
        return self.shown and super().is_due()

    def _refresh_network(self) -> None:
        """The network file, once a week. Without a newer one the copy in the cache stays; without
        any, there is nothing to draw and the reason is the layer's error."""
        file = self.network_file()
        age = store.age(file)
        if age is not None and age < NETWORK_SECONDS:
            return
        try:
            _status, body, _headers = get(roads._latest_asset(rail_format.ASSET_NAME), NETWORK_TIMEOUT, min_gap=1.0)
            rail_format.check(body)
        except (SourceError, ValueError) as error:
            if age is None:
                raise SourceError(f"rail network file: {error}") from error
            return
        # get() has undone the asset's gzip (#65): the cache keeps the file as its name says.
        store.write_bytes(file, body if body[:2] == rail_format.GZIP_MAGIC else gzip.compress(body, mtime=0))

    def _read_status(self) -> dict:
        try:
            document = json.loads((store.read_bytes(self.stamp_file()) or b"{}").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        return document if isinstance(document, dict) else {}

    def fetch(self) -> None:
        self._refresh_network()
        # A failed reading is not the layer's failure: the network is there, and the last reading is
        # shown until it is too old. The file is written either way, so the page is asked again only
        # after STATUS_SECONDS.
        document = self._read_status()
        try:
            _status, body, _headers = get(STATUS_URL, STATUS_TIMEOUT, min_gap=1.0)
            document = {"read": time.time(), "lines": parse_status(body)}
        except (SourceError, ValueError, UnicodeDecodeError):
            pass
        store.write_bytes(self.stamp_file(), json.dumps(document, ensure_ascii=False).encode("utf-8"))

    def parse(self):
        data = store.read_bytes(self.network_file())
        if data is None:
            raise OSError("no rail network file in the cache")
        document = rail_format.read(data)
        return document, float(document["built_epoch"])

    def reload(self) -> None:
        super().reload()
        document = self.items if isinstance(self.items, dict) else {"lines": [], "stations": []}
        self.items = []
        self._frame_key = None
        self._load_status()
        self._prepared, self._lines, self._stations = {}, [], []
        paths = {line["code"]: line["paths"] for line in document["lines"]}
        for code in rail_format.CODES:
            if code in paths:
                self._prepared[code] = roads.prepare_polylines(
                    power_grid.polylines_of([{"xy": path} for path in paths[code]]))
                self._lines.append({"key": f"line-{code}", "code": code, "name": line_title(code)})
        for station in document["stations"]:
            codes = [code for code in rail_format.CODES if code in station["lines"]]
            if codes:
                self._stations.append({
                    "key": f"station-{station['name']}-{codes[0]}", "name": station["name"], "lines": codes,
                    "lon": station["lon"] / rail_format.SCALE, "lat": station["lat"] / rail_format.SCALE})
        if isinstance(self.selected, dict):
            self.selected = next((item for item in self._lines + self._stations
                                  if item["key"] == self.selected.get("key")), None)

    def _load_status(self) -> None:
        document = self._read_status()
        lines, read = document.get("lines"), document.get("read")
        good = isinstance(lines, dict) and isinstance(read, (int, float))
        self._status = lines if good else {}
        self._status_time = float(read) if good else 0.0

    def clear(self) -> None:
        super().clear()
        self._lines, self._stations, self._prepared, self._status = [], [], {}, {}
        self._frame_key = self._owners = None

    def situation(self, code: str) -> dict | None:
        """The Metrô's reading of a line, while it is recent."""
        if time.time() - self._status_time > STATUS_MAX_AGE:
            return None
        return self._status.get(code)

    # -- drawing ------------------------------------------------------------------------
    def build(self, view: View) -> LayerRender:
        if not self._prepared:
            self._owners = None
            return LayerRender(None, STATION_COLOUR)
        selected = self.selected.get("key") if isinstance(self.selected, dict) else None
        frame_key = (view_key(view), id(self._prepared), selected)
        if frame_key != self._frame_key:
            codes = sorted(self._prepared, key=lambda code: f"line-{code}" != selected)   # the selected one on top
            layers, self._owners = network.draw_groups(
                view, [(code, self._prepared[code], LINES[code][1]) for code in codes])
            self._drawn_codes = codes
            station = selected if selected and selected.startswith("station-") else None
            markers = network.place_marks(view, self._stations, STATION_COLOUR, STATION_MARK, MARK_MIN_ZOOM,
                                          NAME_MIN_ZOOM, station)
            self._render = LayerRender(None, STATION_COLOUR, line_layers=layers, markers=markers)
            self._frame_key = frame_key
        return self._render

    def hit_test_all(self, x: int, y: int, radius: float | None = None):
        """A click selects the station at the cell, by its mark or name, else the line."""
        radius = CLICK_RADIUS if radius is None else radius
        if not self.drawn:
            return []
        hit = network.mark_at(self.last_markers, x, y, radius)
        if hit is not None:
            return [hit]
        near = network.group_at(self._owners, x, y, min(radius, 1.0))
        if near is None:
            return []
        code = self._drawn_codes[near[1]]
        return [(near[0], next(line for line in self._lines if line["code"] == code))]

    def credits(self) -> list[str]:
        if not (self.enabled and self.shown and self.drawn):
            return []
        # OpenStreetMap, the source of the network, is always in the core's own credit line (#89).
        fresh = any(self.situation(code) for code in STATUS_LINES)
        return [_("Line situation: Metrô (metro.sp.gov.br)")] if fresh else []

    # -- legend and info box -------------------------------------------------------------
    def legend_key(self):
        return tuple(("━", LINES[line["code"]][1], line["code"] if line["code"].isdigit() else line["name"])
                     for line in self._lines)

    def troubles(self) -> list[tuple[str, dict]]:
        """[(code, situation)] of the lines whose situation calls attention."""
        found = ((line["code"], self.situation(line["code"])) for line in self._lines)
        return [(code, situation) for code, situation in found if situation and not situation.get("kind")]

    def legend_lines(self) -> list[SidebarLine]:
        lines = super().legend_lines()
        if not self.key_in_legend():
            return lines
        troubles = self.troubles()
        rows = [((("▲", situation["colour"], f"{line_title(code)}: {situation['text']}"),))
                for code, situation in troubles[:TROUBLE_ROWS]]
        items = self.legend_key()
        rows += [items[start:start + LEGEND_ROW] for start in range(0, len(items), LEGEND_ROW)]
        out = lines[:1] + [SidebarLine(text="", legend_items=row) for row in rows]
        if len(troubles) > TROUBLE_ROWS:
            out.insert(1 + TROUBLE_ROWS, SidebarLine(text=_("+%d more") % (len(troubles) - TROUBLE_ROWS)))
        return out

    def _situation_text(self, code: str) -> str:
        situation = self.situation(code)
        if situation:
            return InfoValue(situation["text"], situation["colour"])
        if code in STATUS_LINES:
            return _("N/A")
        return _("no open source")

    def info_rows(self) -> list[tuple[str, str]]:
        item = self.selected
        if not item:
            return []
        if "lines" in item:
            rows = [(_("NAME"), item["name"])]
            for code in item["lines"]:   # one row a line: six of them stop at Palmeiras-Barra Funda
                situation = self.situation(code)
                text = f"{line_title(code)} · {situation['text']}" if situation else line_title(code)
                rows.append((_("LINE"), InfoValue(text, LINES[code][1])))
            return rows + [(_("SOURCE"), self._sources(item["lines"]))]
        code = item["code"]
        stations = sum(code in station["lines"] for station in self._stations)
        rows = [(_("LINE"), InfoValue(item["name"], LINES[code][1])), (_("OPERATOR"), LINES[code][2]),
                (_("SITUATION"), self._situation_text(code))]
        situation = self.situation(code)
        if situation and situation.get("detail"):
            rows.append((_("DETAIL"), situation["detail"]))
        if situation and situation.get("updated"):
            rows.append((_("UPDATED"), situation["updated"]))
        return rows + [(_("STATIONS"), str(stations)), (_("SOURCE"), self._sources([code]))]

    def _sources(self, codes: list[str]) -> str:
        return "OpenStreetMap" + (" · Metrô" if any(self.situation(code) for code in codes) else "")
