"""Customers without power in the area of Enel SP (enel_falta_luz), on the GRANDE SP tab (#46).

Enel SP serves 24 of the 39 municipalities of the RMSP, the city of São Paulo among them (ENEL_CODES;
the others are served by EDP SP and Neoenergia Elektro, which publish no live outage data). Its page
"Ocorrências de Falta de Luz" reads a JSON servlet with no key:

- the summary (SUMMARY_URL): the time of Enel's last update, the stage of its emergency plan, and per
  municipality the customers, the customers without power, the open outages and the crews;
- the outages of one municipality (PAGE_URL), PAGE_SIZE to a page, biggest first: the
  neighbourhood ("bairro"), customers affected, type, status and the forecast of each one.

The summary is read every REFRESH_SECONDS while the layer is on; the outages of the capital in the
same pass, at most MAX_PAGES pages (the biggest outages first: on a stormy day the rest is left out,
and the legend says so). Each "bairro" of the capital is one of its 96 districts (GeoSampa's
distrito_municipal; all 78 names matched on 29/12/2026), so the capital is tinted by district and the
other 23 municipalities as a whole, over the IBGE outlines. A "bairro" that names no district is
counted in the legend only.

The colour of a municipality or a district is its number of customers without power (SCALE), more than
75 of them (#69); with fewer it has no outline, no fill and no label, and its count shows when it is clicked. The
inside is a tint of the colour and the outline the colour itself, over the INMET warnings (#77). The count of a
municipality goes beside its name in the city temperature layer (#78). Enel gives the
customers of each municipality, not of each district, so a share is shown in the municipality's info
box only. The outlines (IBGE's municipal mesh of the state, GeoSampa's districts)
are downloaded once and looked at again every 30 days.

Enel's terms of use forbid copying or retransmitting the site's content without its written
licence: the layer reads the servlet from the user's machine at a low rate, shows it to that user
only, credits Enel SP while drawn, and the tests use made-up answers, not recorded ones. The layer
is off when the tab opens and asks nothing while it is off.
"""

from __future__ import annotations

import json
import math
import time
import unicodedata
import urllib.parse
from datetime import datetime, timedelta, timezone

import numpy as np

from terrascope.api import CFG, CLICK_RADIUS, LayerRender, Marker, SidebarLine, View, format_number

from terrascope_rmsp import store
from terrascope_rmsp._i18n import N_, _
from terrascope_rmsp.sources.cge import _label_point, city_label_cells, thin, title_case
from terrascope_rmsp.sources.sabesp import _inside
from terrascope_br_core import drawn
from terrascope_br_core.base import SourceLayer, key
from terrascope_br_core.geo import Ring, dot_codes, draw_outlines, view_key
from terrascope_br_core.net import SourceError, get
from terrascope_br_core.sources import inmet

SERVLET_URL = "https://www.enel.com.br/bin/enel/servlet/ocorrencias"
SITE = "pt-saopaulo"
SUMMARY_URL = f"{SERVLET_URL}?site={SITE}"
PAGE_SIZE = 100                     # the servlet's page holds up to 400; the site asks 10 at a time
MAX_PAGES = 5                       # outages of the capital read in one pass: the 500 biggest
MESH_URL = ("https://servicodados.ibge.gov.br/api/v3/malhas/estados/35"
            "?formato=application/vnd.geo%2Bjson&intrarregiao=municipio&qualidade=intermediaria")
DISTRICTS_URL = ("https://wfs.geosampa.prefeitura.sp.gov.br/geoserver/geoportal/wfs?service=WFS&version=2.0.0"
                 "&request=GetFeature&typeNames=geoportal:distrito_municipal&outputFormat=application/json"
                 "&srsName=EPSG:4326")
# IBGE Censo 2022, table 9922: the occupied private households (variable 381) of each district (level N10) of
# the capital. Enel gives no customer total per district (every outage carries the capital's), so a district's
# share is estimated from its households, scaled to Enel's total for the capital (#64).
HOUSEHOLDS_URL = ("https://servicodados.ibge.gov.br/api/v3/agregados/9922/periodos/2022/variaveis/381"
                  "?localidades=N10%5BN6%5B3550308%5D%5D&classificacao=1%5B6795%5D")
REFRESH_SECONDS = 10 * 60
STALE_SECONDS = 60 * 60             # Enel updates the page every 15 minutes or so
OUTLINE_SECONDS = 30 * 24 * 3600
OUTLINE_RETRY_SECONDS = 3600        # wait after a failed outline download while an old copy is there
TIMEOUT = 30.0
OUTLINE_TIMEOUT = 60.0
THIN_DEGREES = 0.0005               # about 55 m
BRAZIL = timezone(timedelta(hours=-3))   # São Paulo has had no summer time since 2019
CAPITAL = "3550308"
# The municipalities Enel SP serves (ANEEL's SIGEL, "Distribuidora por município"), by IBGE code.
ENEL_CODES = {
    "3505708": "Barueri", "3509205": "Cajamar", "3510609": "Carapicuíba", "3513009": "Cotia",
    "3513801": "Diadema", "3515004": "Embu das Artes", "3515103": "Embu-Guaçu",
    "3522208": "Itapecerica da Serra", "3522505": "Itapevi", "3525003": "Jandira", "3526209": "Juquitiba",
    "3529401": "Mauá", "3534401": "Osasco", "3539103": "Pirapora do Bom Jesus", "3543303": "Ribeirão Pires",
    "3544103": "Rio Grande da Serra", "3547304": "Santana de Parnaíba", "3547809": "Santo André",
    "3548708": "São Bernardo do Campo", "3548807": "São Caetano do Sul", "3549953": "São Lourenço da Serra",
    CAPITAL: "São Paulo", "3552809": "Taboão da Serra", "3556453": "Vargem Grande Paulista",
}
OTHER_CITIES = 39 - len(ENEL_CODES)   # served by EDP SP and Neoenergia Elektro
# Enel's names that are not the IBGE ones once accents and case are set aside.
ALIASES = {"embu": "3515004", "vargem grande": "3556453"}
# Customers without power: (lowest count, colour). Below the first one an area has no outline and no
# label: on an ordinary day almost every municipality and district has a few dozen (3,402 in the 24 on
# 29/12/2026, 09:13), and showing those hid the map (#69).
SCALE = ((76, "#f9c74f"), (1000, "#f3722c"), (10000, "#c1121f"))
OUTLINE_COLOR = "#8c98a4"
LABEL_COLOR = "#f0f0f0"
DISTRICT_OUTLINE_ZOOM = 192.0       # the 96 districts' grey edges; below it the coloured outlines alone
CITY_LABEL_ZOOM = 128.0             # the label of a municipality: [count][share]
DISTRICT_LABEL_ZOOM = 300.0         # the label of a district, name [count][share]: three presses of + (1.5 each)
# Share of the class colour in the tint inside an area: over inmet.TINT_STRENGTH, to tell the first
# class from the yellow of a "Perigo Potencial".
FILL_STRENGTH = 0.36
# Layers under this one, in the order drawn, whose cells the fill replaces (False) or leaves (True):
# rain and the CGE states are read by their colour, while a warning still shows around the area (#77).
UNDER = (("br_global_rain", True), ("br_inmet_alerts", False), ("br_pmsp_cge", True))
TEMPERATURES = "br_global_temp"     # the layer with the names of the municipalities
REGIONS = "br_pmsp_cge"             # the layer with the names of the subprefeituras
NAME_OFFSET = 2                     # the name starts after the dot (or the weather icon) and a blank
CLEAR_ROWS = (0, -1, 1, 2)          # rows tried, from its own, for a label the city of São Paulo's would cover
DISTRICT_ROW = 1                    # the row of a district's label, from its point
STATUSES = {
    "em preparacao": N_("preparing"),
    "em deslocamento": N_("on the way"),
    "em execucao": N_("in progress"),
}


def plain(text: str) -> str:
    """A name without accents, in lower case, with hyphens as spaces: "Embu-Guaçu" -> "embu guacu"."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    letters = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(letters.replace("-", " ").lower().split())


_CODES = {plain(name): code for code, name in ENEL_CODES.items()} | ALIASES


def municipality_code(name: str) -> str | None:
    """The IBGE code of an Enel municipality name, or None for a name not in ENEL_CODES."""
    return _CODES.get(plain(name))


def enel_time(text) -> float | None:
    """Epoch of an Enel time ("29/12/2026 09:13:39", São Paulo time), or None."""
    try:
        return datetime.strptime(str(text).strip(), "%d/%m/%Y %H:%M:%S").replace(tzinfo=BRAZIL).timestamp()
    except (TypeError, ValueError):
        return None


def _count(value) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else 0


def parse_summary(body: bytes) -> dict:
    """The summary answer: {"update", "stage", "teams", "municipalities": [...]}, each municipality
    with its IBGE code. A municipality whose name is not known is left out. Raises ValueError."""
    document = json.loads(body.decode("utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("data"), list):
        raise ValueError("no municipalities in the answer")
    meta = document.get("meta") if isinstance(document.get("meta"), dict) else {}
    municipalities = []
    for entry in document["data"]:
        if not isinstance(entry, dict):
            continue
        code = municipality_code(entry.get("municipio"))
        if code is None:
            continue
        municipalities.append({
            "code": code, "enel_name": str(entry.get("municipio")),
            "total": _count(entry.get("clientesTotais")), "without": _count(entry.get("clientesSemLuz")),
            "items": _count(entry.get("totalItems")),
            "teams_active": _count(entry.get("qtdEquipeEmAtividade")), "teams": _count(entry.get("qtdEquipeTotal")),
        })
    if not municipalities:
        raise ValueError("no known municipality in the answer")
    stage = meta.get("estagioOperacao")
    return {"update": enel_time(meta.get("lastUpdate")), "stage": None if stage is None else str(stage),
            "teams": _count(meta.get("totalEquipes")), "municipalities": municipalities}


def parse_page(body: bytes) -> tuple[list[dict], int, bool]:
    """(outages, number of pages, whether there is a next page) of one page of outages. Raises
    ValueError."""
    document = json.loads(body.decode("utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("data"), list):
        raise ValueError("no outages in the answer")
    meta = document.get("meta") if isinstance(document.get("meta"), dict) else {}
    outages = []
    for entry in document["data"]:
        if not isinstance(entry, dict):
            continue
        outages.append({
            "bairro": " ".join(str(entry.get("bairro") or "").split()),
            "affected": _count(entry.get("totalAfetados")),
            "status": plain(entry.get("status")),
            "planned": plain(entry.get("tipo")) == "programado",
            "forecast": enel_time(entry.get("previsao")),
        })
    return outages, _count(meta.get("totalPages")), bool(meta.get("hasNext"))


def page_url(municipality: str, page: int) -> str:
    query = urllib.parse.urlencode({"site": SITE, "municipio": municipality, "page": page, "pageSize": PAGE_SIZE,
                                    "sortBy": "totalAfetados", "sortOrder": "desc"})
    return f"{SERVLET_URL}?{query}"


def compact_outlines(payload: dict, code_field: str, name_field: str, codes=None) -> dict:
    """{code: {"name", "rings"}} of the polygons of a GeoJSON answer, outer rings thinned; only the
    `codes` given, when given. Raises ValueError when none is left."""
    features = payload.get("features") if isinstance(payload, dict) else None
    out: dict[str, dict] = {}
    for feature in features if isinstance(features, list) else []:
        if not isinstance(feature, dict):
            continue
        properties = feature.get("properties") or {}
        code = str(properties.get(code_field) or "")
        if not code or (codes is not None and code not in codes):
            continue
        geometry = feature.get("geometry") or {}
        polygons = {"Polygon": [geometry.get("coordinates")],
                    "MultiPolygon": geometry.get("coordinates")}.get(geometry.get("type"), [])
        rings = []
        for polygon in polygons or []:
            if isinstance(polygon, list) and polygon and isinstance(polygon[0], list) and len(polygon[0]) >= 4:
                points = [[round(float(p[0]), 6), round(float(p[1]), 6)] for p in polygon[0]]
                rings.append(thin(points, THIN_DEGREES))
        if rings:
            entry = out.setdefault(code, {"name": str(properties.get(name_field) or ""), "rings": []})
            entry["rings"] += rings
    if not out:
        raise ValueError("no outline in the answer")
    return out


def count_text(count: int) -> str:
    """1643 -> "1.643" in pt-BR, "1,643" in English."""
    digits = f"{count:,}"
    return digits.replace(",", ".") if format_number(0.5, 1) == "0,5" else digits


def share_text(part: int, total: int, estimated: bool = False) -> str:
    """"0.45%", "≈0.45%" for an estimate; "<0.01%" for a share that would round to 0.00% (an
    estimate is no closer than that)."""
    if not total:
        return ""
    share = 100.0 * part / total
    if 0 < share < 0.005:
        return "<" + format_number(0.01, 2) + "%"
    return ("≈" if estimated else "") + format_number(share, 2 if share < 10 else 1) + "%"


def parse_households(payload) -> dict[str, int]:
    """{plain district name: occupied households} of the IBGE answer (HOUSEHOLDS_URL). Its names read
    "Água Rasa - São Paulo - SP"; GeoSampa's, "AGUA RASA": both meet as plain() names. Raises
    ValueError when no district is in the answer."""
    try:
        series = payload[0]["resultados"][0]["series"]
    except (IndexError, KeyError, TypeError) as error:
        raise ValueError("no districts in the answer") from error
    households = {}
    for entry in series if isinstance(series, list) else []:
        try:
            name = str(entry["localidade"]["nome"]).split(" - ")[0]
            value = int(str(entry["serie"]["2022"]))
        except (KeyError, TypeError, ValueError):
            continue
        if value > 0:
            households[plain(name)] = value
    if not households:
        raise ValueError("no districts in the answer")
    return households


def label_text(item: dict) -> str:
    """"Santa Cecília [63][≈0,15%]" for a district (the share is an estimate), "[806][0,45%]" for a
    municipality, whose name is on the map already; without a total, the count alone."""
    total = item.get("total") or 0
    share = share_text(item["without"], total, estimated=item["kind"] == "district") if total else ""
    text = f"[{count_text(item['without'])}]" + (f"[{share}]" if share else "")
    return f"{item['name']} {text}" if item["kind"] == "district" else text


def _span(x: int, y: int, length: int) -> set[tuple[int, int]]:
    """The cells of a text, with a blank one at each end."""
    return {(x + dx, y) for dx in range(-1, length + 1)}


def _beside(name: tuple[int, int, int], length: int) -> list[tuple[int, int]]:
    """Where a count of `length` cells may go beside a municipality's label (column, row, length), the
    best first: the row below, from the start of the name (after "• "), then above it, then the same
    rows up to the end of the name."""
    x, y, width = name
    start, end = x + NAME_OFFSET, x + width - length
    return [(start, y + 1), (start, y - 1), (end, y + 1), (end, y - 1)]


def _places_inside(rows: dict[int, list[int]], length: int, blocked: set) -> list[tuple[int, int]]:
    """Where a text of `length` cells fits whole inside an area ({row: columns}, in order), clear of
    the `blocked` cells: the place nearest the middle of the area, or none."""
    count = sum(len(columns) for columns in rows.values())
    if not count:
        return []
    middle_x = sum(sum(columns) for columns in rows.values()) / count
    middle_y = sum(row * len(columns) for row, columns in rows.items()) / count
    best = None
    for row, columns in rows.items():
        inside = set(columns)
        run = 0
        for x in range(columns[0], columns[-1] + 1):
            run = run + 1 if x in inside and (x, row) not in blocked else 0
            if run >= length + 2:                     # a blank cell at each end
                start = x - length
                # A cell is about twice as tall as it is wide.
                away = abs(start + length / 2 - middle_x) + 2 * abs(row - middle_y)
                if best is None or away < best[0]:
                    best = (away, start, row)
    return [best[1:]] if best else []


def colour_of(count: int) -> str | None:
    colour = None
    for lowest, value in SCALE:
        if count >= lowest:
            colour = value
    return colour


def scale_labels() -> list[str]:
    labels = []
    for index, (lowest, _colour) in enumerate(SCALE):
        if index + 1 < len(SCALE):
            labels.append(f"{count_text(lowest)}–{count_text(SCALE[index + 1][0] - 1)}")
        else:
            labels.append(f"{count_text(lowest)}+")
    return labels


def clock_text(epoch: float | None) -> str:
    if epoch is None:
        return _("N/A")
    return datetime.fromtimestamp(epoch, BRAZIL).strftime("%d/%m %H:%M")


class EnelOutagesLayer(SourceLayer):
    # Drawn after the layers that tint the map, so its areas show over them, and after the names of
    # the municipalities, so the counts go beside them.
    name = "enel_falta_luz"
    draw_after = ("br_global_rain", "br_global_temp", "br_radar", "br_pmsp_cge", "br_inmet_alerts", "sabesp_pressao")
    toggle_key = ""                              # the legend line switches it (every letter is taken)
    switch_action = "enel_falta_luz.toggle"
    source_name = _("Energy · customers without power (Enel SP)")
    info_title = _("POWER OUTAGES")
    credit = ""   # named by credits() while drawn: the layer is off by default
    refresh_seconds = REFRESH_SECONDS
    stale_after_seconds = STALE_SECONDS

    def __init__(self) -> None:
        super().__init__()
        self.shown = False                       # off when the tab opens
        self.capital: dict = {}                  # pages read, outages read and left out, unmatched customers
        self.stage: str | None = None
        self._outline_tried: dict[str, float] = {}
        self._generation = 0
        self._outline_key = None
        self._outline_layers: list[tuple[list[str], str]] = []
        self._fill_key = None
        self._fill: dict[tuple[int, int], str] = {}
        self._land_mask = None
        self._visible_key = None
        self._visible: dict[str, dict[int, list[int]]] = {}   # {area id: {row: columns}} (_cells_in_view)
        self._view: View | None = None

    # -- download and cache -----------------------------------------------------------
    def stamp_file(self):
        return store.path("enel", "ocorrencias.json")

    def _outline_file(self, name: str):
        return store.path("enel", f"{name}.json")

    def is_due(self) -> bool:
        return self.shown and super().is_due()

    def _read(self, file) -> dict:
        try:
            loaded = json.loads((store.read_bytes(file) or b"{}").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def fetch(self) -> None:
        try:
            _status, body, _headers = get(SUMMARY_URL, TIMEOUT, min_gap=1.0)
            summary = parse_summary(body)
        except (ValueError, UnicodeDecodeError) as error:
            raise SourceError(f"Enel: {error}") from error
        capital = next((city for city in summary["municipalities"] if city["code"] == CAPITAL), None)
        if capital is not None and capital["items"]:
            summary["capital"] = self._capital_outages(capital["enel_name"], capital["items"])
        store.write_bytes(self.stamp_file(), json.dumps(dict(summary, checked=time.time()),
                                                        ensure_ascii=False).encode("utf-8"))
        problems = [problem for problem in (
            self._refresh_outline("municipios", MESH_URL, "codarea", None, set(ENEL_CODES)),
            self._refresh_outline("distritos", DISTRICTS_URL, "cd_distrito_municipal", "nm_distrito_municipal", None),
        ) if problem]
        if problems:
            raise SourceError("; ".join(problems))
        self._refresh_households()

    def _refresh_households(self) -> None:
        """The capital's households by district (HOUSEHOLDS_URL), kept OUTLINE_SECONDS. Without them the
        districts show no share: a failure is not an error of the layer."""
        file = self._outline_file("domicilios")
        age = store.age(file)
        if age is not None and age < OUTLINE_SECONDS:
            return
        if time.time() - self._outline_tried.get("domicilios", 0.0) < OUTLINE_RETRY_SECONDS:
            return
        self._outline_tried["domicilios"] = time.time()
        try:
            _status, body, _headers = get(HOUSEHOLDS_URL, OUTLINE_TIMEOUT, min_gap=1.0)
            households = parse_households(json.loads(body.decode("utf-8")))
        except (SourceError, ValueError, UnicodeDecodeError):
            return
        store.write_bytes(file, json.dumps({"checked": time.time(), "households": households},
                                           ensure_ascii=False).encode("utf-8"))

    def _capital_outages(self, enel_name: str, expected: int) -> dict:
        """The outages of the capital, at most MAX_PAGES pages. A page that fails ends the reading:
        what was read is kept, and the legend says the reading is partial."""
        outages, pages, read = [], 1, 0
        for page in range(1, MAX_PAGES + 1):
            try:
                _status, body, _headers = get(page_url(enel_name, page), TIMEOUT, min_gap=1.0)
                found, pages, more = parse_page(body)
            except (SourceError, ValueError, UnicodeDecodeError):
                break
            outages += found
            read = page
            if not more:
                break
        return {"outages": outages, "pages_read": read, "pages": max(pages, read), "expected": expected}

    def _refresh_outline(self, name: str, url: str, code_field: str, name_field: str | None, codes) -> str:
        """Download an outline file when it is missing or older than OUTLINE_SECONDS. Returns the
        reason of a failure when no copy is there (the layer cannot draw), else ""."""
        file = self._outline_file(name)
        age = store.age(file)
        if age is not None and age < OUTLINE_SECONDS:
            return ""
        if age is not None and time.time() - self._outline_tried.get(name, 0.0) < OUTLINE_RETRY_SECONDS:
            return ""
        self._outline_tried[name] = time.time()
        source = "IBGE" if name == "municipios" else "GeoSampa"
        try:
            _status, body, _headers = get(url, OUTLINE_TIMEOUT, min_gap=1.0)
            outlines = compact_outlines(json.loads(body.decode("utf-8")), code_field, name_field or "nome", codes)
        except (SourceError, ValueError, UnicodeDecodeError) as error:
            return "" if age is not None else f"{source}: {error}"
        store.write_bytes(file, json.dumps({"checked": time.time(), "outlines": outlines},
                                           ensure_ascii=False).encode("utf-8"))
        return ""

    def parse(self):
        document = self._read(self.stamp_file())
        if not document:
            self.capital, self.stage = {}, None
            return [], None
        cities = self._read(self._outline_file("municipios")).get("outlines") or {}
        districts = self._read(self._outline_file("distritos")).get("outlines") or {}
        capital = document.get("capital") if isinstance(document.get("capital"), dict) else None
        update = document.get("update")
        items = []
        for city in document.get("municipalities") or []:
            code = city.get("code")
            if code == CAPITAL and capital is not None and districts:
                households = self._read(self._outline_file("domicilios")).get("households") or {}
                items += self._district_items(capital, districts, update, _count(city.get("total")), households)
                continue
            outline = cities.get(code)
            if outline:
                items.append(self._item("city", code, ENEL_CODES.get(code, outline["name"]), outline["rings"],
                                        dict(city, update=update)))
        self.stage = document.get("stage")
        self._capital_state(capital, districts)
        selected = self.selected
        if isinstance(selected, dict):
            self.selected = next((item for item in items if item["id"] == selected.get("id")), None)
        self._generation += 1
        return items, float(update) if isinstance(update, (int, float)) else None

    def _capital_state(self, capital: dict | None, districts: dict) -> None:
        if capital is None:
            self.capital = {}
            return
        names = {plain(entry["name"]) for entry in districts.values()}
        unmatched = sum(outage["affected"] for outage in capital.get("outages") or []
                        if plain(outage.get("bairro")) not in names) if districts else 0
        self.capital = {"read": len(capital.get("outages") or []), "expected": capital.get("expected", 0),
                        "pages_read": capital.get("pages_read", 0), "pages": capital.get("pages", 0),
                        "unmatched": unmatched}

    def _district_items(self, capital: dict, districts: dict, update, capital_total: int = 0,
                        households: dict | None = None) -> list[dict]:
        by_name = {plain(entry["name"]): code for code, entry in districts.items()}
        # Each district's customers, estimated: its households scaled so the 96 add up to Enel's total for
        # the capital (about 1.41 customers a household on 29/12/2026). 0 (no share) without either.
        households = {code: _count((households or {}).get(plain(entry["name"])))
                      for code, entry in districts.items()}
        factor = capital_total / sum(households.values()) if capital_total and sum(households.values()) else 0.0
        totals: dict[str, dict] = {code: {"without": 0, "items": 0, "statuses": {}, "forecast": None, "planned": 0,
                                          "spelling": ""} for code in districts}
        for outage in capital.get("outages") or []:
            code = by_name.get(plain(outage.get("bairro")))
            if code is None:
                continue
            total = totals[code]
            total["spelling"] = total["spelling"] or outage.get("bairro") or ""
            total["without"] += _count(outage.get("affected"))
            total["items"] += 1
            total["planned"] += 1 if outage.get("planned") else 0
            status = outage.get("status") or ""
            total["statuses"][status] = total["statuses"].get(status, 0) + 1
            forecast = outage.get("forecast")
            if isinstance(forecast, (int, float)) and (total["forecast"] is None or forecast > total["forecast"]):
                total["forecast"] = forecast
        # GeoSampa's names have no accents ("FREGUESIA DO O"): Enel's spelling of the same name
        # ("Freguesia do Ó") is shown when the district has an outage.
        return [self._item("district", code, totals[code].pop("spelling") or title_case(entry["name"].lower()),
                           entry["rings"], dict(totals[code], update=update, households=households[code],
                                                total=round(households[code] * factor)))
                for code, entry in districts.items()]

    def _item(self, kind: str, code: str, name: str, raw_rings, values: dict) -> dict:
        rings = [Ring(points) for points in raw_rings if len(points) >= 4]
        lon, lat = _label_point(rings) if rings else (0.0, 0.0)
        without = _count(values.get("without"))
        return dict(values, kind=kind, id=f"{kind}-{code}", code=code, name=name, without=without,
                    color=colour_of(without), rings=rings, lon=lon, lat=lat,
                    area=sum((r.max_lon - r.min_lon) * (r.max_lat - r.min_lat) for r in rings))

    def clear(self) -> None:
        super().clear()
        self._outline_key = None
        self._outline_layers = []
        self._fill_key = None
        self._fill = {}

    # -- drawing --------------------------------------------------------------------------
    def render_with_land(self, view: View, land_mask, *extra) -> LayerRender:
        # The fill follows the land or water under the area, as the INMET warnings' (inmet.tint).
        self._land_mask = land_mask
        try:
            return self.render(view)
        finally:
            self._land_mask = None

    def build(self, view: View) -> LayerRender:
        self._view = view
        areas = [item for item in self.items if item["rings"] and any(ring.touches(view) for ring in item["rings"])]
        if not areas:
            return LayerRender(None, OUTLINE_COLOR)
        outline_key = (view_key(view), self._generation)
        if outline_key != self._outline_key:
            # No cells in the full colour (#64): the grey edges of the districts, then each class's areas outlined in
            # braille in its colour, the worst class last (on top). All in line_layers: the core draws a
            # layer's `lines` after its line_layers, and the grey would cover the colours.
            layers = []
            districts = [ring for item in areas if item["kind"] == "district" for ring in item["rings"]]
            if districts and view.zoom >= DISTRICT_OUTLINE_ZOOM:
                layers.append((draw_outlines(districts, view), OUTLINE_COLOR))
            for _lowest, colour in SCALE:
                rings = [ring for item in areas if item["color"] == colour for ring in item["rings"]]
                if rings:
                    layers.append((draw_outlines(rings, view), colour))
            self._outline_layers = layers
            self._outline_key = outline_key
        markers = self._labels(view, areas)
        cells = self._fill_cells(view, areas)
        return LayerRender(None, OUTLINE_COLOR, markers=markers,
                           bg_cells=cells | self._label_cells(view, markers, cells),
                           line_layers=list(self._outline_layers) or None)

    def _fill_cells(self, view: View, areas: list[dict]) -> dict[tuple[int, int], str]:
        """The cells of each area in a class of SCALE, tinted in its colour, the worst class last. The
        cells its outline crosses are part of it: a warning's full-colour edge would hide the line."""
        if view.zoom < inmet.TINT_ZOOM:
            return {}   # there a municipality is about one cell, and the warnings are in full colour
        mask = self._land_mask
        colours = (CFG["map"]["land_color"], CFG["map"]["water_color"], CFG["map"].get("transparent_blend_color"))
        fill_key = (view_key(view), self._generation, None if mask is None else hash(mask.tobytes()), colours)
        if fill_key != self._fill_key:
            land = None if mask is None else view.to_cell_coverage(mask) >= 0.5
            outlines = {colour: lines for lines, colour in self._outline_layers}
            fill: dict[tuple[int, int], str] = {}
            for _lowest, colour in SCALE:
                group = [item["rings"] for item in areas if item["color"] == colour]
                if not group:
                    continue
                cells = set(inmet.warning_cells([{"groups": group, "color": colour}], view, land, edges=False))
                rows, cols = np.nonzero(dot_codes(outlines[colour], view))
                cells.update(zip(cols.tolist(), rows.tolist()))
                on_land, on_water = (inmet.tint(colour, base, FILL_STRENGTH) for base in colours[:2])
                fill.update({(x, y): on_land if land is None or land[y, x] else on_water for x, y in cells})
            self._fill, self._fill_key = fill, fill_key
        left: set[tuple[int, int]] = set()
        for name, stays in UNDER:
            under = drawn.render_of(name, view)
            cells = (under.bg_cells or {}) if under else {}
            left = left.union(cells) if stays else left.difference(cells)
        return {cell: colour for cell, colour in self._fill.items() if cell not in left} if left else self._fill

    @staticmethod
    def _label_cells(view: View, markers: list[Marker], filled: dict) -> dict[tuple[int, int], str]:
        """The cells where a label crosses the full-colour edge of a warning or of a CGE state, on
        which its letters cannot be read, in a tint (inmet.name_cells)."""
        cells: dict[tuple[int, int], str] = {}
        for name in ("br_inmet_alerts", REGIONS):
            under = drawn.render_of(name, view)
            cells.update((under.bg_cells or {}) if under else {})
        return inmet.name_cells(markers, cells | filled)

    def _labels(self, view: View, areas: list[dict]) -> list[Marker]:
        """The label (label_text) of each area in a class of SCALE, from CITY_LABEL_ZOOM on for a
        municipality and DISTRICT_LABEL_ZOOM for a district, the biggest first; a label that would touch
        another one is left out. The selected area with customers without power is always labelled.
        The count of a municipality goes beside its name on the map; where the name is not drawn, the
        label has it. An area whose point is out of the view is labelled on its part in view (#81)."""
        names = self._city_names(view)
        # The core leaves out a label that touches one of an earlier layer: the names of the
        # municipalities, and the Sé's under the city of São Paulo's (#69).
        city = city_label_cells(view)
        blocked = city | {(x, y + 1) for x, y in city}
        for x, y, length in names.values():
            blocked |= _span(x, y, length)
        regions = drawn.render_of(REGIONS, view)
        for marker in regions.markers if regions else ():
            if marker.label:
                blocked |= _span(int(marker.x), int(marker.y), len(marker.label))
        taken: set = set()
        markers = []
        selected_id = self.selected.get("id") if isinstance(self.selected, dict) else None
        for item in sorted(areas, key=lambda item: -item["without"]):
            is_city = item["kind"] == "city"
            zoom = CITY_LABEL_ZOOM if is_city else DISTRICT_LABEL_ZOOM
            selected = item["id"] == selected_id
            if not item["without"] or not (selected or (item["color"] and view.zoom >= zoom)):
                continue
            text = label_text(item)
            name = names.get(plain(item["name"])) if is_city else None
            if name:
                places = _beside(name, len(text))
            else:
                if is_city:
                    text = f"{item['name']} {text}"
                cell = view.to_cell(item["lon"], item["lat"])
                if cell is None:
                    places = _places_inside(self._cells_in_view(view, item), len(text), blocked | taken)
                else:
                    # A district's label goes a row below its point: the CGE layer names the
                    # subprefeitura, which often has the district's name and centre, at that point.
                    row = cell[1] + (0 if is_city else DISTRICT_ROW)
                    places = [(cell[0] - len(text) // 2, row + move) for move in CLEAR_ROWS]
            inside = [(x, y) for x, y in places if 0 <= y < view.height and 0 <= x <= view.width - len(text)]
            free = [(x, y) for x, y in inside if not _span(x, y, len(text)) & (blocked | taken)]
            if not free and not (selected and inside):
                continue
            x, y = (free or inside)[0]
            taken |= {(x + dx, y) for dx in range(len(text))}
            markers.append(Marker(x, y, LABEL_COLOR, label=text, item=item, selected=selected))
        return markers

    def _cells_in_view(self, view: View, item: dict) -> dict[int, list[int]]:
        """{row: columns, in order} of the cells of the view inside an area."""
        visible_key = (view_key(view), self._generation)
        if visible_key != self._visible_key:
            self._visible, self._visible_key = {}, visible_key
        if item["id"] not in self._visible:
            rows: dict[int, list[int]] = {}
            for x, y in sorted(inmet.warning_cells([{"rings": item["rings"], "color": OUTLINE_COLOR}], view, edges=False)):
                rows.setdefault(y, []).append(x)
            self._visible[item["id"]] = rows
        return self._visible[item["id"]]

    @staticmethod
    def _city_names(view: View) -> dict[str, tuple[int, int, int]]:
        """{plain name: (column, row, length) of its label} of the municipalities the temperature layer
        names in this view."""
        render = drawn.render_of(TEMPERATURES, view)
        names: dict[str, tuple[int, int, int]] = {}
        for marker in render.markers if render else ():
            # A selected city has a second marker, the weather icon over the label's first character.
            if marker.label and len(marker.label) > 1 and isinstance(marker.item, dict):
                names[plain(marker.item.get("name"))] = (int(marker.x), int(marker.y), len(marker.label))
        return names

    def hit_test_all(self, x: int, y: int, radius: float | None = None):
        """A click on a count, or anywhere inside a municipality or district of Enel, selects it."""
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
                return [(radius, item)]   # after any marker of the other layers at the click
        return []

    def credits(self) -> list[str]:
        if not (self.enabled and self.shown and self.drawn):
            return []
        credits = [_("Outages: Enel SP")]
        if any(item["kind"] == "district" for item in self.items):
            credits.append(_("GeoSampa (CC BY-SA 4.0), City of São Paulo"))
        if any(item["kind"] == "district" and item.get("total") for item in self.items):
            credits.append(_("Households: IBGE, Censo 2022"))
        return credits

    # -- legend and info box -------------------------------------------------------------
    def legend_key(self):
        return key(*zip((colour for _lowest, colour in SCALE), scale_labels()))

    def legend_lines(self) -> list[SidebarLine]:
        lines = super().legend_lines()
        if not self.key_in_legend():
            return lines
        lines.append(SidebarLine(text=_("not shown: %(most)d or fewer, or no open data (EDP SP, Elektro: %(cities)d cities)")
                                 % {"most": SCALE[0][0] - 1, "cities": OTHER_CITIES}))
        capital = self.capital
        if capital and capital["read"] < capital["expected"]:
            lines.append(SidebarLine(text=_("capital: the %(read)d biggest of %(total)d outages")
                                     % {"read": capital["read"], "total": capital["expected"]}))
        if capital and capital.get("unmatched"):
            lines.append(SidebarLine(text=_("capital: %s without power in no district")
                                     % count_text(capital["unmatched"])))
        return lines

    def info_rows(self) -> list[tuple[str, str]]:
        item = self.selected
        if not item:
            return []
        without = count_text(item["without"])
        if item["kind"] == "city":
            rows = [(_("CITY"), item["name"])]
            share = share_text(item["without"], item.get("total", 0))
            rows.append((_("WITHOUT POWER"), _("%(count)s of %(total)s (%(share)s)")
                         % {"count": without, "total": count_text(item.get("total", 0)), "share": share}
                         if share else without))
            rows.append((_("OUTAGES"), count_text(item.get("items", 0))))
            rows.append((_("CREWS"), _("%(active)d at work of %(total)d")
                         % {"active": item.get("teams_active", 0), "total": item.get("teams", 0)}))
        else:
            rows = [(_("DISTRICT"), item["name"])]
            share = share_text(item["without"], item.get("total", 0), estimated=True)
            rows.append((_("WITHOUT POWER"), _("%(count)s of ≈%(total)s (%(share)s)")
                         % {"count": without, "total": count_text(item.get("total", 0)), "share": share}
                         if share else without))
            if share:
                rows.append((_("CUSTOMERS"), _("estimated: %(households)s households (IBGE, Censo 2022), "
                                               "scaled to Enel's total for the capital")
                             % {"households": count_text(item.get("households", 0))}))
            rows.append((_("OUTAGES"), count_text(item.get("items", 0))))
            statuses = item.get("statuses") or {}
            parts = [f"{statuses[status]} {_(label)}" for status, label in STATUSES.items() if statuses.get(status)]
            if parts:
                rows.append((_("STATUS"), " · ".join(parts)))
            if item.get("planned"):
                rows.append((_("PLANNED"), str(item["planned"])))
            if item.get("forecast"):
                rows.append((_("FORECAST"), clock_text(item["forecast"])))
            capital = self.capital
            if capital and capital["read"] < capital["expected"]:
                rows.append((_("READING"), _("partial: the %(read)d biggest of %(total)d outages")
                             % {"read": capital["read"], "total": capital["expected"]}))
        rows.append((_("UPDATED"), clock_text(item.get("update"))))
        if self.stage is not None:
            rows.append((_("STAGE"), self.stage))
        rows.append((_("SOURCE"), "Enel SP"))
        return rows
