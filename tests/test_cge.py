"""CGE flood-risk states by region (br_pmsp_cge): the image map, the
colours of the states, the GeoSampa outlines and the layer. The real page and
image of 21/11/2026 (every region in watch) and a coarse copy of the GeoSampa
answer are in tests/data; the other states are painted on a copy of the image."""

import io
import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from terrascope import api, testing
from terrascope.api import View
from terrascope_rmsp import store
from terrascope_rmsp.sources import cge

DATA = Path(__file__).parent / "data"
PAGE = (DATA / "cge_alertas.html").read_text(encoding="utf-8")
IMAGE = (DATA / "cge_alertas.png").read_bytes()
REGIONS = json.loads((DATA / "geosampa_subprefeituras.json").read_text(encoding="utf-8"))
FLOODS = (DATA / "cge_alagamentos_18112026.html").read_text(encoding="utf-8")


def _painted(*circles) -> bytes:
    """The real image with (x, y, radius, colour) discs painted on it."""
    image = Image.open(io.BytesIO(IMAGE)).convert("RGB")
    draw = ImageDraw.Draw(image)
    for x, y, radius, colour in circles:
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=colour)
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def test_the_image_map_names_the_32_regions_and_each_has_an_outline():
    areas = cge.parse_areas(PAGE)
    codes = {code for code, *_rest in areas}
    assert len(areas) == 32 and len(codes) == 32
    assert codes == set(cge.compact_regions(REGIONS))


def test_on_a_quiet_day_every_region_is_in_watch():
    states = cge.read_states(PAGE, IMAGE)
    assert len(states) == 32 and {region["state"] for region in states.values()} == {"observacao"}
    assert states["SE"]["name"] == "Sé"


@pytest.mark.parametrize("colour, state", [
    ((255, 255, 0), "atencao"), ((255, 151, 0), "iminencia"), ((255, 0, 0), "alerta"),
    ((240, 240, 112), "atencao"),  # yellow at half strength over the grey of the map
])
def test_a_painted_region_takes_the_state_of_its_colour(colour, state):
    # Sé is the circle at (157, 153); Lapa at (114, 140) stays grey.
    states = cge.read_states(PAGE, _painted((157, 153, 10, colour)))
    assert states["SE"]["state"] == state
    assert states["LA"]["state"] == "observacao"


def test_grey_white_black_and_the_river_blue_are_not_states():
    for colour in ((225, 225, 225), (255, 255, 255), (0, 0, 0), (69, 69, 69), (51, 153, 204)):
        assert cge.pixel_state(*colour) == "observacao"


def test_pages_without_the_map_are_errors():
    with pytest.raises(ValueError):
        cge.parse_areas("<html>manutenção</html>")
    with pytest.raises(ValueError):
        cge.read_states(PAGE, b"not a png")
    with pytest.raises(ValueError):
        cge.compact_regions({"features": []})


def test_thinning_keeps_the_ends_and_drops_close_points():
    ring = [[0.0, 0.0], [0.0001, 0.0], [0.0002, 0.0], [0.01, 0.0], [0.01, 0.01], [0.0, 0.0]]
    thinned = cge.thin(ring, 0.001)
    assert thinned[0] == ring[0] and thinned[-1] == ring[-1] and [0.0001, 0.0] not in thinned


# -- the layer ---------------------------------------------------------------------

def _write(states: dict, age: float = 0.0) -> None:
    store.write_bytes(store.path("cge", "subprefeituras.json"), json.dumps(cge.compact_regions(REGIONS)).encode())
    store.write_bytes(store.path("cge", "alertas.json"), json.dumps(
        {"time": time.time() - age, "regions": {code: {"name": code, "state": state}
                                                 for code, state in states.items()}}).encode())


@pytest.fixture
def layer():
    made = cge.CgeAlertsLayer()
    made.enabled = True
    yield made
    for name in ("subprefeituras.json", "alertas.json", "alagamentos.json"):
        store.path("cge", name).unlink(missing_ok=True)


CITY = View(-46.6, -23.6, 64, 120, 40)


def test_regions_in_a_state_are_coloured_and_marked_the_rest_only_outlined(layer):
    _write({"SE": "alerta", "LA": "atencao"})
    layer.reload()
    assert len(layer.regions) == 32
    assert [item["code"] for item in layer.items] == ["LA", "SE"]   # most severe drawn last
    render = layer.build(CITY)
    assert any(line.strip("⠀ ") for line in render.lines)    # every outline
    assert {marker.item["code"] for marker in render.markers} == {"LA", "SE"}
    colours = set(render.bg_cells.values())   # this far out, a region is all edge cells
    assert {cge.STATES[state][0] for state in ("alerta", "atencao")} <= colours
    layer.select(next(marker.item for marker in render.markers if marker.item["code"] == "SE"))
    rows = dict(layer.info_rows())
    assert rows["STATE"] == "alert" and rows["SOURCE"] == "CGE"


def test_a_region_over_the_whole_view_keeps_its_state_colour(layer):
    # The INMET layer names a warning over the whole view instead of drawing it; a
    # CGE region keeps its fill, since its colour is its state.
    _write({"SE": "alerta"})
    layer.reload()
    region = layer.items[0]
    view = View(region["lon"], region["lat"], 16384, 12, 4)
    cells = layer.build(view).bg_cells
    assert len(cells) == 12 * 4, "the view must lie inside the region for this test"
    assert set(cells.values()) == {
        cge.inmet.tint(cge.STATES["alerta"][0], api.CFG["map"]["land_color"], cge.FILL_STRENGTH)}


def test_a_quiet_day_has_outlines_and_no_colour(layer):
    # #21: a region in "watch" is not filled, so on a quiet day the map under the city shows.
    _write({})
    layer.reload()
    render = layer.render(CITY)
    assert render.lines and not render.markers and not render.bg_cells
    lines = layer.legend_lines()
    assert len(lines) == 3 and lines[1].legend_items and lines[2].legend_items


def test_the_key_has_the_states_on_one_line_and_the_flood_points_on_another(layer):
    # #28: the two groups never share a row.
    _write({})
    layer.reload()
    layer.render(CITY)
    title, states, floods = layer.legend_lines()
    assert [label for _glyph, _colour, label in states.legend_items] == [
        label for _colour, label in cge.STATES.values()]
    assert [label for _glyph, _colour, label in floods.legend_items] == ["passable", "impassable"]
    assert floods.text == "Floods:"   # #44: the line names its group
    with testing.in_language("pt_BR"):
        floods = layer.legend_lines()[2]
        assert floods.text == "Alagamentos:"
        assert [label for _glyph, _colour, label in floods.legend_items] == ["transitável", "intransitável"]
    assert title.text == "CGE-PMSP monitoring" and title.choices


def test_old_states_are_not_shown_as_current(layer):
    _write({"SE": "alerta"}, age=2 * 3600)
    layer.reload()
    render = layer.build(CITY)
    assert render.lines and not render.markers and not render.bg_cells
    assert "no update since" in layer.legend_lines()[1].text


def test_nothing_is_drawn_far_out_or_away_from_the_city(layer):
    _write({"SE": "alerta"})
    layer.reload()
    assert layer.build(View(-46.6, -23.6, 8, 120, 40)).lines is None
    assert layer.build(View(-43.2, -22.9, 64, 120, 40)).lines is None   # Rio de Janeiro


def test_fetch_reads_the_page_the_image_and_the_outlines_once(layer, monkeypatch):
    testing.patch_core(monkeypatch, fetching=True)
    asked = []

    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        asked.append(url)
        if url == cge.REGIONS_URL:
            return 200, json.dumps(REGIONS).encode(), {}
        if url == cge.PAGE_URL:
            return 200, PAGE.encode(), {}
        if url == cge.FLOODS_URL:
            return 200, FLOODS.encode(), {}
        return 200, _painted((157, 153, 10, (255, 151, 0))), {"Last-Modified": "Sat, 21 Nov 2026 20:31:11 GMT"}

    monkeypatch.setattr(cge, "get", fake_get)
    layer.fetch()
    layer.fetch()
    assert asked.count(cge.REGIONS_URL) == 1   # the outlines are kept 30 days
    layer.reload()
    assert [item["code"] for item in layer.items] == ["SE"] and layer.items[0]["state"] == "iminencia"
    assert layer.data_time == pytest.approx(1795293071.0)   # the image's Last-Modified


def test_the_layer_is_switched_on_its_legend_line(layer):
    assert layer.toggle_key == ""   # every letter is taken (test_entry_points checks the core takes it)
    _write({"SE": "alerta"})
    layer.reload()
    title = layer.legend_lines()[0]
    assert title.action == layer.switch_action and title.choice_index == 0
    layer.press_legend(layer.switch_action)
    assert not layer.shown and layer.render(CITY).lines is None


@pytest.mark.parametrize("colour, state", [
    ((240, 112, 112), "alerta"),     # red at half strength over the grey
    ((153, 0, 0), "alerta"),         # dark red
    ((240, 188, 112), "iminencia"),  # orange at half strength
])
def test_faded_and_dark_state_colours_keep_their_state(colour, state):
    assert cge.pixel_state(*colour) == state


def test_an_image_without_the_state_legend_is_an_error_not_all_watch():
    grey = Image.new("RGB", (400, 537), (225, 225, 225))
    out = io.BytesIO()
    grey.save(out, format="PNG")
    with pytest.raises(ValueError, match="legend"):
        cge.read_states(PAGE, out.getvalue())


def test_an_image_map_bigger_than_the_image_is_an_error():
    page = PAGE.replace('coords="114,435,10"', 'coords="114,935,10"')   # Parelheiros, below the image
    with pytest.raises(ValueError, match="size"):
        cge.read_states(page, IMAGE)


def test_area_attributes_in_any_order_and_quoting():
    page = """<map><area title='Sé' coords="157,153,10" shape="circle"/><area shape=circle title="X"></map>"""
    assert cge.parse_areas(page) == [("SE", "Sé", 157, 153, 10)]


def test_odd_geosampa_answers_are_errors_not_crashes():
    for payload in ([], "erro", {"features": ["x", {"properties": "y"}, {"geometry": "z"}]}):
        with pytest.raises(ValueError):
            cge.compact_regions(payload)


def test_a_failed_outline_refresh_keeps_the_states_coming(layer, monkeypatch):
    from terrascope_br_core.net import SourceError

    _write({})
    old = time.time() - cge.REGIONS_SECONDS - 10
    import os
    os.utime(store.path("cge", "subprefeituras.json"), (old, old))
    asked = []

    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        asked.append(url)
        if url == cge.REGIONS_URL:
            raise SourceError("HTTP 500")
        if url == cge.PAGE_URL:
            return 200, PAGE.encode(), {}
        if url == cge.FLOODS_URL:
            return 200, FLOODS.encode(), {}
        return 200, _painted((157, 153, 10, (255, 0, 0))), {"Last-Modified": "Sat, 21 Nov 2026 20:31:11 GMT"}

    monkeypatch.setattr(cge, "get", fake_get)
    layer.fetch()
    layer.fetch()
    assert asked.count(cge.REGIONS_URL) == 1   # not again at every refresh
    layer.reload()
    assert [item["code"] for item in layer.items] == ["SE"]


def test_an_unchanged_image_is_not_downloaded_again(layer, monkeypatch):
    sent = []

    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        if url == cge.REGIONS_URL:
            return 200, json.dumps(REGIONS).encode(), {}
        if url == cge.PAGE_URL:
            return 200, PAGE.encode(), {}
        if url == cge.FLOODS_URL:
            return 200, FLOODS.encode(), {}
        sent.append(if_modified_since)
        if if_modified_since:
            return 304, b"", {}
        return 200, _painted((157, 153, 10, (255, 255, 0))), {"Last-Modified": "Sat, 21 Nov 2026 20:31:11 GMT"}

    monkeypatch.setattr(cge, "get", fake_get)
    layer.fetch()
    layer.fetch()
    assert sent == [None, "Sat, 21 Nov 2026 20:31:11 GMT"]
    layer.reload()
    assert [item["state"] for item in layer.items] == ["atencao"]


def test_geosampa_and_its_licence_are_named_while_the_outlines_show(layer):
    _write({})
    layer.reload()
    assert layer.credits() == []                       # nothing drawn yet
    layer.build(CITY)
    (line,) = layer.credits()
    assert line.startswith("GeoSampa (CC BY-SA 4.0)")   # the licence before what a narrow map cuts
    layer.build(View(-43.2, -22.9, 64, 120, 40))      # Rio: not drawn
    assert layer.credits() == []
    layer.build(CITY)
    layer.press_legend(layer.switch_action)            # switched off
    assert layer.credits() == []
    layer.press_legend(layer.switch_action)            # on again: named after the next drawing
    assert layer.credits() == []
    layer.build(CITY)
    assert len(layer.credits()) == 1
    layer.clear()
    assert layer.credits() == []


def test_geosampa_is_named_by_the_layer_not_by_the_tab(layer):
    """The tab line lists CGE (Layer.credit); GeoSampa's licence comes with the outlines (credits())."""
    assert layer.credit == "CGE"
    _write({})
    layer.reload()
    layer.build(CITY)
    assert [text.split(" ")[0] for text in layer.credits()] == ["GeoSampa"]


def test_the_inmet_warnings_keep_their_edge_cells_on_grande_sp():
    # #13: the braille edges asked for on GRANDE SP (BrCore#9) looked odd; the cells are back.
    from terrascope_br_core.sources import inmet
    from terrascope_rmsp import tabs

    assert tabs.grande_sp_tabs()[0]["name"] not in getattr(inmet, "BRAILLE_EDGE_TABS", set())


def test_loading_the_tab_does_not_build_the_core_tab_list():
    # #10: the core loads the plugin tabs before it builds terrascope.core.tabs.TABS.
    # A tab plugin that imports it (here through the INMET layer and the core's UI)
    # freezes the list without its own tab, so GRANDE SP was missing from the bar.
    import subprocess

    code = (
        "import sys\n"
        "from terrascope_rmsp import tabs\n"
        "tabs.grande_sp_tabs()\n"
        "loaded = sorted(m for m in sys.modules if m.startswith(('terrascope.core.ui', 'terrascope.core.tabs')))\n"
        "print(loaded)\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


# ---- region names, flood points, station and forecast ------------------------------

STATIONS_PAGE = (DATA / "cge_estacoes.html").read_text(encoding="utf-8")
STATION_503 = (DATA / "cge_estacao_503.html").read_text(encoding="utf-8")
FORECAST_PAGE = (DATA / "cge_previsao_estendida.html").read_text(encoding="utf-8")
NO_FLOODS = (DATA / "cge_alagamentos_vazio.html").read_text(encoding="utf-8")


def test_the_flood_list_gives_each_region_its_zone_and_points():
    floods = cge.parse_floods(FLOODS)
    assert set(floods) == {"MG", "PJ", "LA", "PI", "MO"}
    assert floods["MG"]["zone"] == "Zona Norte" and floods["LA"]["zone"] == "Zona Oeste"
    first = floods["MG"]["points"][0]
    assert first == {"active": True, "passable": True, "time": "17:18–19:40", "street": "AV MORVAN DIAS DE FIGUEIREDO",
                     "direction": "A SENNA/CASTELO B", "reference": "AV GUILHERME"}
    assert cge.flood_summary(floods["MG"]["points"]) == (1, 2, cge.PASSABLE_COLOR)
    assert cge.flood_summary(floods["PJ"]["points"]) == (1, 1, cge.IMPASSABLE_COLOR)
    assert cge.flood_summary(floods["PI"]["points"]) == (0, 4, None)
    assert cge.parse_floods(NO_FLOODS) == {}
    with pytest.raises(ValueError):
        cge.parse_floods(PAGE)


@pytest.mark.parametrize("name, code", [
    ("Vila Maria/ Vila Guilherme", "MG"), ("Pirituba/Jaraguá", "PJ"), ("Jaçanã/ Tremembé", "JT"),
    ("Aricanduva/ Vila Formosa", "AF"), ("Capela do Socorro", "CS"), ("M Boi Mirim", "MB"), ("Sé", "SE"),
])
def test_region_names_of_the_cge_pages(name, code):
    assert cge.region_code(name) == code


def test_the_station_list_maps_27_regions_to_their_station():
    stations = cge.parse_station_list(STATIONS_PAGE)
    assert len(stations) == 27
    assert stations["SE"] == "503" and stations["PR"] == "504" and stations["CS"] == "846"
    assert "CV" not in stations   # Casa Verde has no station of its own


def _write_floods(floods_time: float | None = None, states: dict | None = None) -> None:
    _write({"SE": "atencao"} if states is None else states)
    store.write_bytes(store.path("cge", "alagamentos.json"), json.dumps(
        {"time": floods_time or time.time(), "regions": cge.parse_floods(FLOODS)}).encode())


ZOOMED = View(-46.65, -23.55, 256, 160, 60)


def test_names_from_the_label_zoom_and_flood_marks_with_their_number(layer):
    _write_floods()
    layer.reload()
    labels = {marker.label: marker for marker in layer.build(ZOOMED).markers if marker.label}
    names = {region["region"] for region in layer.regions}
    assert names & set(labels)                                   # region names drawn
    city = [marker for marker in layer.build(CITY).markers if marker.label]   # zoom 64, the whole city
    assert not names & {marker.label for marker in city}         # no names below the label zoom
    # One active point each: Pirituba/Jaraguá impassable, Vila Maria/Vila Guilherme passable.
    assert sorted((marker.item["code"], marker.label, marker.color) for marker in city) == [
        ("MG", "≈1", cge.PASSABLE_COLOR), ("PJ", "≈1", cge.IMPASSABLE_COLOR)]


def test_names_do_not_cover_each_other(layer):
    _write_floods()
    layer.reload()
    cells = []
    for marker in layer.build(ZOOMED).markers:
        if marker.label:
            cells += [(marker.x + dx, marker.y) for dx in range(len(marker.label))]
    assert len(cells) == len(set(cells))


def test_names_of_two_regions_keep_a_blank_cell_between(layer):
    # "SapopembaSão Mateus": two names that touched read as one.
    view = ZOOMED
    lon = lambda x: view.origin_lon + (x + 0.5) * view.lon_span / view.width   # noqa: E731
    lat = view.origin_lat - 10.5 * view.lat_span / view.height
    def region(name, x, area):
        return {"code": name[:2].upper(), "region": name, "lon": lon(x), "lat": lat, "area": area, "floods": []}
    layer.floods_time = None
    for second_x, drawn in ((20 + len("Sapopemba"), False), (21 + len("Sapopemba"), True)):
        layer.regions = [region("Sapopemba", 20, 2.0), region("São Mateus", second_x, 1.0)]
        names = [marker.label for marker in layer._region_markers(view, set())]
        assert names == (["Sapopemba", "São Mateus"] if drawn else ["Sapopemba"])



def _put_the_se_at_its_point(layer):
    """The outlines of the test are squares; this is where the real Sé's name goes."""
    se = next(region for region in layer.regions if region["code"] == "SE")
    se["lon"], se["lat"] = -46.6380, -23.5514


def _city_row(view):
    return view.to_cell(*cge.CITY_POINT)[1]


@pytest.mark.parametrize("zoom", (128, 144, 256, 512, 1024, 4096))
def test_the_se_is_named_on_the_row_below_the_label_of_the_city(layer, zoom):
    _write({})
    layer.reload()
    _put_the_se_at_its_point(layer)
    view = View(-46.63, -23.55, zoom, 187, 76)
    markers = layer.build(view).markers
    [se] = [marker for marker in markers if marker.item["code"] == "SE"]
    assert se.label and (se.x, se.y) == (view.to_cell(*cge.CITY_POINT)[0] + 2, _city_row(view) + 1)
    # No name touches the city's label, even selected with its temperature.
    city = cge.city_label_cells(view)
    assert not [marker.label for marker in markers
                if any((marker.x + dx, marker.y) in city for dx in range(len(marker.label or "*")))]


def test_the_se_is_not_left_out_for_a_bigger_neighbour_on_its_row(layer):
    view = View(-46.63, -23.55, 144, 187, 76)
    x, y = view.to_cell(*cge.CITY_POINT)
    def region(code, name, x, y, area):
        return {"code": code, "region": name, "area": area, "floods": [],
                "lon": view.origin_lon + (x + 0.5) * view.lon_span / view.width,
                "lat": view.origin_lat - (y + 0.5) * view.lat_span / view.height}
    layer.floods_time = None
    layer.regions = [region("PI", "Pinheiros", x - 8, y + 1, 2.0), region("SE", "Sé", x - 1, y, 1.0)]
    assert [(marker.label, marker.x, marker.y) for marker in layer._region_markers(view, set())] == [
        ("Sé", x + 2, y + 1), ("Pinheiros", x - 8, y + 1)]


@pytest.mark.parametrize("zoom", (64, 256))
def test_the_mark_of_a_state_stays_on_the_row_of_its_name(layer, zoom):
    _write({"SE": "alerta", "MO": "alerta", "PI": "alerta"})
    layer.reload()
    _put_the_se_at_its_point(layer)
    view = View(-46.63, -23.55, zoom, 187, 76)
    rows = {}
    for marker in layer.build(view).markers:
        rows.setdefault(marker.item["code"], set()).add(marker.y)
    assert rows["SE"] == {_city_row(view) + 1}
    assert all(len(rows[code]) == 1 for code in ("SE", "MO", "PI"))


def test_old_flood_points_are_not_shown(layer):
    _write_floods(floods_time=time.time() - 2 * 3600)
    layer.reload()
    assert not [m for m in layer.build(CITY).markers if m.label and m.label.startswith("≈")]
    assert dict(layer._flood_rows(layer.regions[0]))[cge._("FLOODS")] == cge._("N/A")


def test_a_click_on_a_name_selects_the_region(layer):
    _write_floods()
    layer.reload()
    layer.last_markers = layer.build(ZOOMED).markers      # what the core keeps of the frame
    named = next(marker for marker in layer.last_markers if marker.label and not marker.label.startswith("≈"))
    hits = layer.hit_test_all(named.x + len(named.label) - 1, named.y)
    assert hits and hits[0][1]["region"] == named.label


def test_the_info_box_lists_the_floods_of_the_region(layer, monkeypatch):
    _write_floods()
    layer.reload()
    monkeypatch.setattr(layer, "_region_details",
                        lambda code: {"station": "S", "forecast": [(cge._("FORECAST"), "F")]})
    region = next(region for region in layer.regions if region["code"] == "MG")
    layer.selected = region
    rows = layer.info_rows()
    values = [value for _name, value in rows]
    assert ("ZONE" in [name for name, _value in rows] or cge._("ZONE") in [name for name, _value in rows])
    assert any("Av. Morvan Dias de Figueiredo" in value for value in values)
    assert "S" in values and (cge._("FORECAST"), "F") in rows


def test_region_details_read_the_station_and_the_city_forecast(monkeypatch):
    from datetime import datetime

    from terrascope_rmsp.sources import cge_weather as wp

    pages = {cge.STATIONS_URL: STATIONS_PAGE, cge.STATION_URL.format(post="503"): STATION_503,
             wp.CGE_FORECAST_URL: FORECAST_PAGE}
    monkeypatch.setattr(wp, "cached_page", lambda url, keep: pages[url])
    forecast_day = wp.parse_cge_forecast(FORECAST_PAGE)[0]["date"]
    now = datetime.fromisoformat(forecast_day + "T10:00").replace(tzinfo=wp.SAO_PAULO_TIME)
    station, forecast = cge.region_details("SE", now)
    assert "\u00a0°C" in station                          # the unit stays with its number
    assert [name for name, _value in forecast][:2] == [cge._("TODAY"), cge._("TOMORROW")]
    assert forecast[-1] == ("", cge._("(whole city)"))
    assert cge.region_details("CV", now)[0] == cge._("no CGE station in this region")


def test_a_failed_flood_list_keeps_the_states_updating(layer, monkeypatch):
    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        if url == cge.REGIONS_URL:
            return 200, json.dumps(REGIONS).encode(), {}
        if url == cge.PAGE_URL:
            return 200, PAGE.encode(), {}
        if url == cge.FLOODS_URL:
            raise cge.SourceError("HTTP 503")
        return 200, _painted((157, 153, 10, (255, 0, 0))), {}

    monkeypatch.setattr(cge, "get", fake_get)
    layer.fetch()
    layer.reload()
    assert [item["state"] for item in layer.items] == ["alerta"] and layer.floods_time is None


def test_a_failed_alert_image_keeps_the_flood_list(layer, monkeypatch):
    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        if url == cge.REGIONS_URL:
            return 200, json.dumps(REGIONS).encode(), {}
        if url == cge.FLOODS_URL:
            return 200, FLOODS.encode(), {}
        raise cge.SourceError("HTTP 503")

    monkeypatch.setattr(cge, "get", fake_get)
    with pytest.raises(cge.SourceError):
        layer.fetch()
    _write({})
    layer.reload()
    assert layer.floods_time is not None
    assert {region["code"] for region in layer.regions if region["floods"]} == {"MG", "PJ", "LA", "PI", "MO"}


def test_the_selected_region_follows_a_reload(layer):
    _write({})
    layer.reload()
    layer.selected = next(region for region in layer.regions if region["code"] == "PJ")
    _write_floods(states={"PJ": "alerta"})
    layer.reload()
    assert layer.selected["state"] == "alerta" and layer.selected["floods"]


def test_active_points_first_then_the_latest():
    points = [{"active": False, "passable": True, "time": f"{hour:02d}:00–{hour:02d}:30", "street": f"R {hour}"}
              for hour in (8, 12, 17, 18, 19)] + [{"active": True, "passable": False, "time": "09:00–", "street": "AV A"}]
    layer = cge.CgeAlertsLayer()
    layer.floods_time = time.time()
    rows = layer._flood_rows({"floods": points})
    # Three points are listed, the rest as "+3 more".
    assert [value.split(" ")[0] for _name, value in rows[1:4]] == ["09:00", "19:00", "18:00"]
    assert rows[4] == ("", f"+3\u00a0{cge._('more')}")


def test_today_and_tomorrow_are_matched_by_date(monkeypatch):
    from datetime import datetime, timedelta

    from terrascope_rmsp.sources import cge_weather as wp

    pages = {cge.STATIONS_URL: STATIONS_PAGE, wp.CGE_FORECAST_URL: FORECAST_PAGE}
    monkeypatch.setattr(wp, "cached_page", lambda url, keep: pages[url])
    first = datetime.fromisoformat(wp.parse_cge_forecast(FORECAST_PAGE)[0]["date"] + "T21:00")
    evening_before = (first - timedelta(days=1)).replace(tzinfo=wp.SAO_PAULO_TIME)
    _station, forecast = cge.region_details("CV", evening_before)   # the forecast starts tomorrow
    assert [name for name, _value in forecast] == [cge._("TOMORROW"), ""]


def test_names_keep_clear_of_the_state_markers(layer):
    _write_floods(states={code: "alerta" for code in cge.REGION_CODES.values()})
    layer.reload()
    markers = layer.build(ZOOMED).markers
    glyphs = {(marker.x, marker.y) for marker in markers if marker.glyph}
    labelled = {(marker.x + dx, marker.y) for marker in markers if marker.label for dx in range(len(marker.label))}
    assert glyphs and not glyphs & labelled


def test_the_zone_is_in_the_interface_language(layer):
    _write_floods()
    layer.reload()
    by_code = {region["code"]: region["zone"] for region in layer.regions}
    assert by_code["MG"] == by_code["CV"] == cge._("North zone")   # one from the list, one from the table


def test_every_region_has_a_zone_even_on_a_day_without_floods(layer):
    _write({})
    layer.reload()
    assert len(cge.REGION_ZONES) == 32 and set(cge.REGION_ZONES) == set(cge.REGION_CODES.values())
    assert all(region["zone"] for region in layer.regions)


def test_the_layer_is_drawn_after_the_city_outlines_and_before_the_radar():
    # #14: plugin layers draw in entry-point name order; drawn before br_municipios,
    # the CGE edges were hidden where a subprefeitura border is a city border.
    from terrascope_br_core.sources import ibge
    from terrascope_rmsp.sources import chuva_online

    assert ibge.MunicipalityOutlinesLayer.name < cge.CgeAlertsLayer.name < chuva_online.RadarLayer.name


def test_only_regions_in_a_state_are_filled_and_the_cge_state_is_stronger_than_the_inmet_tint(layer):
    # #13: full-colour edge cells, as the INMET warnings, and no braille edges; #15: a region
    # in a state is filled; #21: the regions in "watch" are not. A state reads over an INMET
    # warning of the same colour.
    _write({"SE": "alerta", "LA": "atencao"})
    layer.reload()
    land = api.CFG["map"]["land_color"]
    render = layer.build(ZOOMED)
    edges = {cge.STATES[state][0] for state in ("alerta", "atencao")}
    insides = {cge.inmet.tint(edge, land, cge.FILL_STRENGTH) for edge in edges}
    assert set(render.bg_cells.values()) == edges | insides
    assert not render.line_layers
    assert cge.FILL_STRENGTH > cge.inmet.TINT_STRENGTH

# -- the edges of the colour reading ---------------------------------------------
# Synthetic arrays, so each threshold of pixel_states, region_state and parse is
# pinned at its exact value (the gaps a mutation run of cge.py left open).

@pytest.mark.parametrize("colour, state", [
    ((240, 59, 0), "alerta"), ((240, 60, 0), "iminencia"),       # hue 14.75 | 15
    ((240, 191, 0), "iminencia"), ((240, 192, 0), "atencao"),    # hue 47.75 | 48
    ((181, 240, 0), "atencao"), ((180, 240, 0), "observacao"),   # hue 74.75 | 75 (green on top)
    ((240, 0, 60), "alerta"), ((240, 0, 61), "observacao"),      # hue 345 | 344.75 (magenta)
    ((200, 139, 139), "alerta"), ((200, 141, 141), "observacao"),  # saturation around 0.3
    ((90, 0, 0), "alerta"), ((89, 0, 0), "observacao"),          # value around 0.35
])
def test_the_hue_saturation_and_value_bounds_of_each_state(colour, state):
    assert cge.pixel_state(*colour) == state


def test_pixel_states_keeps_the_shape_of_the_array():
    rgb = np.array([[[255, 0, 0], [255, 151, 0]], [[255, 255, 0], [225, 225, 225]]])
    assert cge.pixel_states(rgb).tolist() == [[3, 2], [1, 0]]


def _disc(size: int, x: int, y: int, radius: int, state: str) -> np.ndarray:
    """A size x size state array, watch everywhere but a disc in the given state."""
    ys, xs = np.mgrid[0:size, 0:size]
    states = np.zeros((size, size), dtype=np.int64)
    states[(xs - x) ** 2 + (ys - y) ** 2 <= radius * radius] = cge.ORDER.index(state)
    return states


def test_a_region_reads_only_the_pixels_inside_its_circle():
    full = _disc(21, 10, 10, 5, "alerta")
    assert cge.region_state(full, 10, 10, 5) == "alerta"
    # The corners of the square around the circle are not inside it.
    corners = np.full((21, 21), cge.ORDER.index("alerta")) - full
    assert cge.region_state(corners, 10, 10, 5) == "observacao"
    # The circle's own rim counts: a ring of radius 5 alone is more than the share.
    rim = full - _disc(21, 10, 10, 4, "alerta")
    assert cge.region_state(rim, 10, 10, 5) == "alerta"


def test_a_region_on_the_edge_of_the_image_does_not_read_the_other_side():
    states = np.zeros((20, 30), dtype=np.int64)
    states[:, -4:] = cge.ORDER.index("alerta")      # the right edge
    states[-4:, :] = cge.ORDER.index("atencao")     # the bottom edge
    assert cge.region_state(states, 0, 0, 5) == "observacao"    # top left corner
    assert cge.region_state(states, 29, 0, 5) == "alerta"
    assert cge.region_state(states, 0, 19, 5) == "atencao"


def test_the_share_of_coloured_pixels_is_a_lower_bound(monkeypatch):
    # A circle of radius 2 has 13 pixels: 13 x 0.15 = 1.95, so 2 coloured pixels are enough.
    states = np.zeros((5, 5), dtype=np.int64)
    states[2, 2] = cge.ORDER.index("iminencia")
    assert cge.region_state(states, 2, 2, 2) == "observacao"
    states[2, 3] = cge.ORDER.index("iminencia")
    assert cge.region_state(states, 2, 2, 2) == "iminencia"
    # Exactly at the share (1 of the 5 pixels of radius 1 at 0.2) is enough too.
    monkeypatch.setattr(cge, "COLORED_SHARE", 0.2)
    one = np.zeros((3, 3), dtype=np.int64)
    one[1, 1] = cge.ORDER.index("atencao")
    assert cge.region_state(one, 1, 1, 1) == "atencao"


def test_the_most_common_state_wins_and_a_tie_goes_to_the_most_severe():
    states = np.zeros((5, 5), dtype=np.int64)
    states[1:4, 1] = cge.ORDER.index("alerta")       # 3 pixels
    states[1:4, 2:4] = cge.ORDER.index("atencao")    # 6 pixels
    assert cge.region_state(states, 2, 2, 2) == "atencao"
    states[1:4, 3] = cge.ORDER.index("alerta")       # now 6 alert, 3 attention
    assert cge.region_state(states, 2, 2, 2) == "alerta"
    tie = np.zeros((3, 3), dtype=np.int64)
    tie[1, 0] = tie[1, 1] = cge.ORDER.index("atencao")
    tie[0, 1] = tie[2, 1] = cge.ORDER.index("iminencia")
    assert cge.region_state(tie, 1, 1, 1) == "iminencia"


def test_without_the_files_there_are_no_regions(layer):
    _write({"SE": "alerta"})
    layer.reload()
    assert layer.regions
    store.path("cge", "subprefeituras.json").unlink()
    assert layer.parse() == ([], None) and layer.regions == []


def test_parse_orders_by_severity_and_reads_unknown_states_as_watch(layer):
    _write({"SE": "alerta", "LA": "atencao", "MO": "iminencia", "PJ": "transbordou", "PI": "atencao"})
    flagged, when = layer.parse()
    assert [region["state"] for region in flagged] == ["atencao", "atencao", "iminencia", "alerta"]
    assert {region["code"] for region in flagged} == {"LA", "PI", "MO", "SE"}
    by_code = {region["code"]: region for region in layer.regions}
    assert by_code["PJ"]["state"] == "observacao" and by_code["PJ"]["color"] == cge.STATES["observacao"][0]
    assert by_code["SE"]["region"] == "SE"     # the name the CGE gave (here the code itself)
    assert when == pytest.approx(time.time(), abs=60)


def test_parse_drops_one_point_rings_and_sums_the_area_of_the_rest(layer):
    _write({})
    outlines = {"XX": {"name": "Teste", "rings": [[[0.0, 0.0], [2.0, 0.0], [2.0, 3.0], [0.0, 0.0]],
                                                 [[5.0, 5.0], [6.0, 5.0], [6.0, 6.0], [5.0, 5.0]],
                                                 [[9.0, 9.0]]]},
                "YY": {"name": "Vazia", "rings": [[[1.0, 1.0]]]}}
    store.write_bytes(store.path("cge", "subprefeituras.json"), json.dumps(outlines).encode())
    layer.parse()
    assert [region["code"] for region in layer.regions] == ["XX"]
    region = layer.regions[0]
    assert len(region["rings"]) == 2 and region["area"] == pytest.approx(2.0 * 3.0 + 1.0 * 1.0)
    assert region["region"] == "Teste"


def test_a_state_file_without_time_has_no_time(layer):
    _write({"SE": "alerta"})
    document = json.loads(store.read_bytes(store.path("cge", "alertas.json")))
    document["time"] = 0
    store.write_bytes(store.path("cge", "alertas.json"), json.dumps(document).encode())
    assert layer.parse()[1] is None


def test_a_new_parse_draws_the_cells_again(layer):
    _write({"SE": "alerta"})
    layer.parse()
    generation = layer._generation
    layer._cells_key = "old"
    layer.parse()
    assert layer._generation == generation + 1 and layer._cells_key is None


# ---- the city of São Paulo selected with a region (#59) -----------------------------

def test_a_region_links_the_city_at_the_se_while_the_ibge_point_is_unknown(layer, monkeypatch):
    from terrascope_br_core.sources import municipalities
    monkeypatch.setattr(municipalities, "ready_places", lambda state: None)
    _write({"SE": "alerta"})
    layer.reload()
    region = next(item for item in layer.regions if item["code"] == "SE")
    [(name, city)] = layer.linked_selection(region)
    assert name == "br_global_temp"
    assert city["name"] == "São Paulo" and city["country"] == "Brazil · SP"
    assert (city["longitude"], city["latitude"]) == cge.CITY_POINT
    assert layer.linked_selection(None) == [] and layer.linked_selection({"region": "x"}) == []


def test_the_linked_city_is_the_ibge_label_once_the_places_of_sp_are_known(monkeypatch):
    from terrascope_br_core.sources import municipalities
    from terrascope_br_core.sources.global_weather import GlobalTempLayer
    seat = (-46.65, -23.57, "3550308", 11_000_000, True, 1.0)
    # The places are kept by the IBGE code of the state (#68: "SP" never found the city).
    places = [(-46.5, -23.4, "3518800", 1_000_000, False, 1.0), seat]
    monkeypatch.setattr(municipalities, "_ready", {"35": (0, places)})
    monkeypatch.setattr(municipalities, "names", lambda: {"3550308": ("São Paulo", "SP")})
    city = cge.city_item()
    # The same item a click on the label selects: same key, so that label is drawn selected.
    assert city == GlobalTempLayer.city_item((-46.65, -23.57, "São Paulo", True, 11_000_000, "Brazil · SP"))


def test_clicking_a_region_selects_the_city_and_clicking_elsewhere_clears_both(layer, monkeypatch):
    from terrascope.core.world import WorldMap
    from terrascope_br_core.sources import municipalities
    from terrascope_br_core.sources.global_weather import GlobalTempLayer
    monkeypatch.setattr(municipalities, "ready_places", lambda state: None)
    _write({"SE": "alerta"})
    layer.reload()
    render = layer.build(CITY)
    layer.last_markers = render.markers
    mark = next(marker for marker in render.markers if marker.item["code"] == "SE")
    city = GlobalTempLayer()
    city.enabled = True
    world = WorldMap([], [city, layer])
    world.select_at(mark.x, mark.y)
    assert layer.selected["code"] == "SE"
    assert city.selected["name"] == "São Paulo"
    assert world.selected_layer is layer     # the info box shows the region
    world.select_at(0, 0)
    assert layer.selected is None and city.selected is None


@pytest.mark.parametrize("age", (0.0, 10 * 86400.0))
def test_the_names_are_read_over_a_warning(layer, age):
    # The full-colour edge of an INMET warning took letters out of the names (#81).
    from terrascope.api import CFG, LayerRender, Marker
    from terrascope_br_core import drawn
    from terrascope_br_core.sources import inmet
    _write({}, age=age)
    layer.reload()
    view = View(-46.63, -23.55, 256, 187, 76)

    class Under:
        enabled = shown = True
    warning, cities = Under(), Under()
    warning.name, cities.name = "br_inmet_alerts", "br_global_temp"
    everywhere = {(x, y): "#ffff00" for x in range(view.width) for y in range(view.height)}
    drawn.note(warning, view, LayerRender(None, "#000000", bg_cells=everywhere))
    drawn.note(cities, view, LayerRender(None, "#000000", markers=[Marker(0, 0, "#ffffff", label="Cotia")]))
    render = layer.build(view)
    letters = {(marker.x + dx, marker.y) for marker in render.markers if marker.label for dx in range(len(marker.label))}
    letters = {cell for cell in letters if cell in everywhere} | {(x, 0) for x in range(5)}
    tint = inmet.tint("#ffff00", CFG["map"]["land_color"])
    assert len(letters) > 5 and render.bg_cells == dict.fromkeys(letters, tint)
