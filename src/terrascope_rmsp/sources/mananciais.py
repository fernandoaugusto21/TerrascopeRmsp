"""Sabesp's water supply systems and how full they are (sabesp_mananciais), on the GRANDE SP tab (#45).

Sabesp's reservoir portal (https://mananciais.sabesp.com.br) reads a public JSON API with no key,
and this layer reads three of its answers:

- `dados/ultima-data`: the day of the latest data ("2026-12-28");
- `sistemas/dados/resumo-diario/<day>`: per production system, the useful volume (% and hm³), its
  change over the day, the day's rain and the month's rain against the month's historical mean;
- `sistemas` and `postos`: the systems with the ids of their elements, and the stations with
  their coordinates. A system is drawn at one of its dams (DAMS, else its first "Barragem ..."
  station with coordinates). These two change rarely and are fetched once a week.

The aggregate "Sistema Integrado Metropolitano" and "Cantareira Velho" (part of the Cantareira)
are left out, as are the ids of the daily summary that the system list does not have (71 repeats
Cotia's figures). A volume above 100% is real (a reservoir over its useful volume) and is shown
as it comes.

The data change once a day; the layer asks every hour while it is on, keeps the last good copy
when the site fails and says so in the legend after three days without an answer. The layer is
off when the tab opens (its own switch on its legend line). Each system is a coloured mark at its
dam, with its name, its volume and how much that changed in the day (an arrow, green up and red
down, as on the portal: #75); clicking it shows the figures of the day.
"""

from __future__ import annotations

import json
import math
import time

from terrascope.api import CLICK_RADIUS, LayerRender, Marker, View, format_number

from terrascope_rmsp import store
from terrascope_rmsp._i18n import N_, _
from terrascope_br_core.base import SourceLayer, key
from terrascope_br_core.net import SourceError, get

API_URL = "https://mananciais.sabesp.com.br/api/v4/"
PAGE_URL = "https://mananciais.sabesp.com.br/"
LATEST_URL = API_URL + "dados/ultima-data"
SYSTEMS_URL = API_URL + "sistemas"
STATIONS_URL = API_URL + "postos"
SUMMARY_URL = API_URL + "sistemas/dados/resumo-diario/{day}"
CHECK_SECONDS = 3600                  # the data change once a day; asked every hour while on
REGISTER_SECONDS = 7 * 24 * 3600      # the systems and stations change rarely
STALE_SECONDS = 3 * 24 * 3600
TIMEOUT = 30.0
# The aggregate has no place on the map; the old Cantareira is part of the Cantareira.
LEFT_OUT = frozenset({"Sistema Integrado Metropolitano", "Cantareira Velho"})
# The dam that stands for each system: the last reservoir of the Cantareira, inside the RMSP
# (Mairiporã; its main reservoir, the Jaguari, is north of Atibaia and out of the tab's view),
# and the main reservoir of the others. A system not listed takes its first dam.
DAMS = {
    "Cantareira": "Barragem Paiva Castro",
    "Alto Tietê": "Barragem Taiaçupeba",
    "Guarapiranga": "Barragem Guarapiranga",
    "Cotia": "Barragem Pedro Beicht",
    "Rio Grande": "Barragem Rio Grande",
    "Rio Claro": "Barragem Ribeirão do Campo",
}
# Volume bands, lowest first: (below this %, colour, legend label).
BANDS = (
    (20.0, "#ff3b30", N_("below 20%")),
    (40.0, "#ff9500", N_("20–40%")),
    (60.0, "#ffd60a", N_("40–60%")),
    (math.inf, "#4ea1ff", N_("60% or more")),
)
NO_DATA_COLOR = "#9aa5b1"
MARK = "◆"
# The day's change of the volume, in the portal's arrows and colours: (sign, colour).
RISE, FALL, SAME = ("↑", "#34c759"), ("↓", "#ff453a"), ("—", NO_DATA_COLOR)


def band_color(volume: float | None) -> str:
    """The colour of a volume (%), by BANDS; grey without one."""
    if volume is None:
        return NO_DATA_COLOR
    return next(colour for limit, colour, _label in BANDS if volume < limit)


def change_mark(change: float | None) -> tuple[str, str] | None:
    """The day's change of the volume (percentage points) as the map shows it, and its colour:
    ("↑0.2", green), ("↓0.1", red), ("—0.0", grey) when it rounds to nothing; None without one."""
    if change is None:
        return None
    rounded = round(change, 1)
    sign, colour = RISE if rounded > 0 else FALL if rounded < 0 else SAME
    return f"{sign}{format_number(abs(rounded), 1)}", colour


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _data(body: bytes):
    """The `data` of an API answer. Raises ValueError."""
    document = json.loads(body.decode("utf-8"))
    if not isinstance(document, dict) or "data" not in document:
        raise ValueError("no data in the answer")
    return document["data"]


def parse_latest(body: bytes) -> str:
    """The day of `dados/ultima-data` ("2026-12-28"). Raises ValueError."""
    day = _data(body)
    if not isinstance(day, str) or len(day) < 10 or day[4] != "-" or day[7] != "-":
        raise ValueError(f"not a day: {day!r}")
    return day[:10]


def parse_register(systems_body: bytes, stations_body: bytes) -> list[dict]:
    """Each system to draw (id, name, its dam and the dam's position) from `sistemas` and
    `postos`. A system with no station with coordinates is left out. Raises ValueError."""
    systems, stations = _data(systems_body), _data(stations_body)
    if not isinstance(systems, list) or not isinstance(stations, list):
        raise ValueError("the systems or stations are not lists")
    placed = {}
    for station in stations:
        if not isinstance(station, dict):
            continue
        lat, lon = _number(station.get("latitude")), _number(station.get("longitude"))
        if lat is not None and lon is not None and isinstance(station.get("id"), int):
            placed[station["id"]] = (" ".join(str(station.get("name") or "").split()), lat, lon)
    out = []
    for system in systems:
        if not isinstance(system, dict) or not isinstance(system.get("id"), int):
            continue
        name = " ".join(str(system.get("name") or "").split())
        if not name or name in LEFT_OUT:
            continue
        own = [placed[element["idElemento"]] for element in system.get("elementos") or []
               if isinstance(element, dict) and element.get("idElemento") in placed]
        dams = [station for station in own if station[0].startswith("Barragem")] or own
        if not dams:
            continue
        dam = next((station for station in dams if station[0] == DAMS.get(name)), dams[0])
        out.append({"id": system["id"], "name": name, "dam": dam[0], "lat": dam[1], "lon": dam[2]})
    return out


def parse_summary(body: bytes) -> dict[int, dict]:
    """The day's figures of each system in `sistemas/dados/resumo-diario/<day>`, by id.
    Raises ValueError."""
    rows = _data(body)
    if not isinstance(rows, list):
        raise ValueError("the summary is not a list")
    out = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("idSistema"), int):
            continue
        out[row["idSistema"]] = {
            "volume": _number(row.get("volumeUtilArmazenadoPorcentagem")),
            "volume_hm3": _number(row.get("volumeUtilArmazenadoHm3")),
            "change": _number(row.get("variacaoVolumeUtil")),
            "rain": _number(row.get("chuva")),
            "rain_month": _number(row.get("chuvaAcumuladaNoMes")),
            "rain_mean": _number(row.get("chuvaMediaHistorica")),
        }
    return out


def day_text(day: str) -> str:
    """"2026-12-28" -> "28/12/2026"."""
    return f"{day[8:10]}/{day[5:7]}/{day[:4]}" if len(day) >= 10 else day


class SabespReservoirsLayer(SourceLayer):
    # Drawn after the GeoSampa detention reservoirs, so the sanitation layers sit together in the
    # draw order and the legend (geosampa_piscinoes, sabesp_mananciais, sabesp_pressao), under
    # the INMET warnings, the CGE regions and the radar. The marks and names are drawn in the
    # core's last pass, over every layer's cells.
    name = "sabesp_mananciais"
    draw_after = ("geosampa_piscinoes",)
    toggle_key = ""                              # the legend line switches it (every letter is taken)
    switch_action = "sabesp_mananciais.toggle"
    source_name = _("Sanitation · reservoirs (Sabesp)")
    info_title = _("SUPPLY SYSTEM")
    credit = ""   # named by credits() while the marks are drawn: the layer is off by default
    refresh_seconds = CHECK_SECONDS
    stale_after_seconds = STALE_SECONDS

    def __init__(self) -> None:
        super().__init__()
        self.shown = False                       # off when the tab opens
        self.day = ""

    # -- download and cache -----------------------------------------------------------
    def stamp_file(self):
        return store.path("sabesp", "mananciais.json")

    def register_file(self):
        return store.path("sabesp", "mananciais_sistemas.json")

    def is_due(self) -> bool:
        return self.shown and super().is_due()

    def _read(self, path) -> dict:
        try:
            loaded = json.loads((store.read_bytes(path) or b"{}").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def _register(self) -> list[dict]:
        """The systems and their dams: from the cache while under a week old, else asked again
        (the old copy stays when that fails)."""
        cached = self._read(self.register_file())
        age = store.age(self.register_file())
        if cached.get("systems") and age is not None and age < REGISTER_SECONDS:
            return cached["systems"]
        try:
            _status, systems, _headers = get(SYSTEMS_URL, TIMEOUT, min_gap=1.0)
            _status, stations, _headers = get(STATIONS_URL, TIMEOUT, min_gap=1.0)
            register = parse_register(systems, stations)
        except (SourceError, ValueError, UnicodeDecodeError) as error:
            if cached.get("systems"):
                return cached["systems"]
            raise SourceError(f"Sabesp reservoirs: {error}") from error
        store.write_bytes(self.register_file(),
                          json.dumps({"systems": register}, ensure_ascii=False).encode("utf-8"))
        return register

    def fetch(self) -> None:
        register = self._register()
        try:
            _status, latest, _headers = get(LATEST_URL, TIMEOUT, min_gap=1.0)
            day = parse_latest(latest)
            _status, body, _headers = get(SUMMARY_URL.format(day=day), TIMEOUT, min_gap=1.0)
            figures = parse_summary(body)
        except (ValueError, UnicodeDecodeError) as error:
            raise SourceError(f"Sabesp reservoirs: {error}") from error
        systems = [dict(system, **figures[system["id"]]) for system in register if system["id"] in figures]
        if not systems:
            raise SourceError("Sabesp reservoirs: no system in the day's summary")
        store.write_bytes(self.stamp_file(), json.dumps(
            {"checked": time.time(), "day": day, "systems": systems}, ensure_ascii=False).encode("utf-8"))

    def parse(self):
        document = self._read(self.stamp_file())
        self.day = str(document.get("day") or "")
        systems = []
        for raw in document.get("systems") or []:
            lat, lon = _number(raw.get("lat")), _number(raw.get("lon"))
            if lat is None or lon is None:
                continue
            systems.append(dict(raw, key=f"mananciais-{raw.get('id')}", lat=lat, lon=lon))
        selected = self.selected
        if isinstance(selected, dict) and selected.get("key"):
            self.selected = next((system for system in systems if system["key"] == selected["key"]), None)
        checked = document.get("checked")
        return systems, float(checked) if isinstance(checked, (int, float)) else None

    # -- drawing --------------------------------------------------------------------------
    def label(self, system: dict) -> str:
        volume = system.get("volume")
        figure = _("N/A") if volume is None else f"{format_number(volume, 0)}%"
        return f"{system['name']} {figure}"

    def build(self, view: View) -> LayerRender:
        markers = []
        for system in self.items:
            cell = view.to_cell(system["lon"], system["lat"])
            if cell is None:
                continue
            colour = band_color(system.get("volume"))
            selected = isinstance(self.selected, dict) and self.selected.get("key") == system["key"]
            markers.append(Marker(cell[0], cell[1], colour, glyph=MARK, item=system, selected=selected))
            label = self.label(system)
            markers.append(Marker(cell[0] + 1, cell[1], colour, label=label, item=system, selected=selected))
            change = change_mark(system.get("change"))
            if change is not None:   # one cell after the label: the core keeps or leaves out both
                markers.append(Marker(cell[0] + 2 + len(label), cell[1], change[1], label=change[0], item=system,
                                      selected=selected))
        return LayerRender(None, NO_DATA_COLOR, markers=markers)

    def hit_test_all(self, x: int, y: int, radius: float | None = None):
        """A click on a system's mark or anywhere along its name selects it."""
        if radius is None:
            radius = CLICK_RADIUS
        hits, seen = [], set()
        for marker in self.last_markers:
            if marker.item is None:
                continue
            span = len(marker.label) if marker.label else 1
            dx = max(marker.x - x, 0, x - (marker.x + span - 1))
            distance = math.hypot(dx, marker.y - y)
            if distance <= radius:
                hits.append((distance, marker.item))
        hits.sort(key=lambda hit: hit[0])
        unique = []
        for distance, item in hits:      # a mark and its name are one system
            if item["key"] not in seen:
                seen.add(item["key"])
                unique.append((distance, item))
        return unique

    def credits(self) -> list[str]:
        if not (self.enabled and self.shown and self.drawn):
            return []
        return [_("Reservoirs: Sabesp (mananciais.sabesp.com.br)")]

    # -- legend and info box -------------------------------------------------------------
    def legend_key(self):
        return key(*((colour, _(label)) for _limit, colour, label in BANDS))

    def info_rows(self) -> list[tuple[str, str]]:
        system = self.selected
        if not system:
            return []
        rows = [(_("SYSTEM"), system["name"]), (_("DAM"), system.get("dam") or _("N/A"))]
        volume, hm3 = system.get("volume"), system.get("volume_hm3")
        if volume is None:
            rows.append((_("VOLUME"), _("N/A")))
        else:
            text = f"{format_number(volume, 1)}%"
            if hm3 is not None:
                text += f" · {format_number(hm3, 1)}\u00a0hm³"
            rows.append((_("VOLUME"), text))
        change = system.get("change")
        if change is not None:
            sign = "+" if change > 0 else ""
            arrow = change_mark(change)[0][0]
            rows.append((_("CHANGE"), f"{arrow} " + _("%s points in the day") % f"{sign}{format_number(change, 2)}"))
        rain = system.get("rain")
        rows.append((_("RAIN"), _("N/A") if rain is None else f"{format_number(rain, 1)}\u00a0mm"))
        month, mean = system.get("rain_month"), system.get("rain_mean")
        if month is not None:
            text = f"{format_number(month, 0)}\u00a0mm"
            if mean is not None:
                text += " " + _("(mean %s mm)") % format_number(mean, 0)
            rows.append((_("RAIN MONTH"), text))
        rows.append((_("DATA OF"), day_text(self.day) if self.day else _("N/A")))
        rows.append((_("SOURCE"), "Sabesp"))
        return rows
