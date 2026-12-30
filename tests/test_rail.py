"""The rail network (#47): the file, the generator, the Metrô's situation page, the lines, stations and
clicks, the legend and the info box."""

from __future__ import annotations

import gzip
import importlib.util
import io
import json
import pathlib
import time

import numpy as np
import pytest

from terrascope import testing
from terrascope.api import View
from terrascope_br_core.net import SourceError, decode_body

from terrascope_rmsp import rail_format, store
from terrascope_rmsp.sources import network, trilhos

ROOT = pathlib.Path(__file__).resolve().parents[1]
PAGE = (ROOT / "tests" / "data" / "metro_situacao.html").read_bytes()
SLOW = PAGE.replace("Operação Normal".encode(), "Velocidade Reduzida".encode()).replace(b"#00E000", b"#FFD600")
FAR, NEAR, CLOSE = (View(-46.63, -23.55, zoom, 160, 50) for zoom in (96, 256, 1024))
NOW = int(time.time())


def _generator():
    spec = importlib.util.spec_from_file_location("build_rail", ROOT / "packaging" / "roads" / "build_rail.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _flat(*points):
    return [round(value * rail_format.SCALE) for point in points for value in point]


def _station(name, lon, lat, *codes):
    return {"name": name, "lines": list(codes), "lon": _flat((lon, 0))[0], "lat": _flat((0, lat))[1]}


def _document():
    return {
        "built": "2026-12-30T00:00:00Z", "built_epoch": NOW,
        "lines": [{"code": "3", "paths": [_flat((-46.80, -23.55), (-46.45, -23.55))]},        # west to east
                  {"code": "1", "paths": [_flat((-46.63, -23.65), (-46.63, -23.45))]},        # south to north
                  {"code": "10", "paths": [_flat((-46.60, -23.70), (-46.50, -23.60))]},
                  {"code": "99", "paths": [_flat((-46.60, -23.40), (-46.50, -23.40))]}],      # a later version's
        "stations": [_station("Sé", -46.63, -23.55, "3", "1"), _station("Brás", -46.615, -23.55, "3", "10"),
                     _station("Futura", -46.55, -23.40, "99")],
    }


def _file(document=None) -> bytes:
    buffer = io.BytesIO()
    rail_format.write(buffer, document or _document())
    return buffer.getvalue()


@pytest.fixture
def layer():
    made = trilhos.RailLayer()
    made.enabled = made.shown = True
    yield made
    for file in (made.stamp_file(), made.network_file()):
        file.unlink(missing_ok=True)


def _loaded(layer, page: bytes | None = PAGE, age: float = 0.0):
    store.write_bytes(layer.network_file(), _file())
    if page is not None:
        store.write_bytes(layer.stamp_file(), json.dumps(
            {"read": time.time() - age, "lines": trilhos.parse_status(page)}).encode())
    layer.reload()
    return layer


def _texts(layer):
    return [item[2] for line in layer.legend_lines() for item in line.legend_items or ()]


# ---- the file --------------------------------------------------------------------------------

def test_the_file_reads_back_and_a_bad_one_is_refused():
    document = rail_format.read(_file())
    assert rail_format.read(gzip.decompress(_file())) == document          # as the download hands it over
    with pytest.raises(ValueError):
        rail_format.read(b"<html>")
    for part, field, value in (("lines", "code", 3), ("lines", "paths", []), ("lines", "paths", [[1, 2]]),
                               ("stations", "lon", 1.5), ("stations", "lines", []), ("stations", "name", None)):
        broken = _document()
        broken[part][0][field] = value
        with pytest.raises(ValueError):
            _file(broken)


def test_each_line_has_its_own_colour():
    colours = [colour for _code, _name, colour, _operator in rail_format.LINES]
    assert len(set(colours)) == len(colours) == len(set(rail_format.CODES))


# ---- the generator -----------------------------------------------------------------------------

def test_a_route_is_a_line_by_its_number_or_its_name():
    code = _generator().line_code
    route = {"type": "route", "route": "train"}
    assert code(dict(route, ref="7", name="Linha 7 - Rubi")) == "7"
    assert code(dict(route, name="Expresso Aeroporto")) == "E"
    assert code({"type": "route", "route": "light_rail", "name": "Aeromóvel GRU: CPTM → TPS3"}) == "G"
    assert code(dict(route, name="Trem de Guararema")) is None
    assert code({"type": "route", "route": "light_rail", "ref": "L1", "name": "VLT Linha 1"}) is None   # Santos
    assert code({"type": "route", "route": "bus", "ref": "7"}) is None
    assert code(dict(route, ref="6", state="construction")) is None


def test_the_stops_of_one_name_and_place_are_one_station():
    build = _generator()
    stations = build.stations_of([
        ("7", "Palmeiras-Barra Funda", -46.6660, -23.5255), ("3", "Palmeiras - Barra Funda", -46.6670, -23.5250),
        ("7", "Lapa (Linha 7)", -46.7040, -23.5150), ("8", "Lapa - Senac", -46.7030, -23.5190),
        ("1", "Santana", -46.6250, -23.5020), ("8", "Santana", -46.9000, -23.5020)])
    assert [(station["name"], station["lines"]) for station in stations] == [
        ("Lapa", ["7"]), ("Lapa - Senac", ["8"]), ("Palmeiras - Barra Funda", ["3", "7"]),
        ("Santana", ["8"]), ("Santana", ["1"])]


def test_a_missing_line_stops_the_build():
    build = _generator()
    line = np.array([(-46.6, -23.5), (-46.5, -23.5)])
    tracks = {code: {1: line} for code in rail_format.CODES if code != "13"}
    stops = [(code, "Sé", -46.6, -23.5) for code in rail_format.CODES]
    with pytest.raises(SystemExit, match="13"):
        build.build_document(tracks, stops, lambda _message: None)
    tracks["13"] = {2: line}
    document = build.build_document(tracks, stops, lambda _message: None)
    assert document["stats"]["stations"] == 1 and len(document["lines"]) == len(rail_format.CODES)


def test_the_generator_reads_the_routes_of_an_extract(tmp_path):
    pytest.importorskip("osmium")
    build = _generator()

    def route(number, ref, way, stop, platform):
        return (f'<relation id="{number}" version="1"><member type="node" ref="{stop}" role="stop"/>'
                f'<member type="way" ref="{way}" role=""/><member type="way" ref="{platform}" role="platform"/>'
                f'<tag k="type" v="route"/><tag k="route" v="train"/><tag k="ref" v="{ref}"/></relation>')

    points = [(-46.60, -23.60), (-46.60, -23.55), (-46.61, -23.55), (-43.20, -22.90), (-43.20, -22.80)]
    nodes = "".join(f'<node id="{i}" version="1" lon="{lon}" lat="{lat}">' + (
        f'<tag k="name" v="Parada {i}"/></node>') for i, (lon, lat) in enumerate(points, 1))
    ways = "".join(f'<way id="{i}" version="1">' + "".join(f'<nd ref="{ref}"/>' for ref in refs) + "</way>"
                   for i, refs in ((1, (1, 2)), (2, (2, 3)), (3, (4, 5))))
    extract = tmp_path / "small.osm"
    extract.write_text('<osm version="0.6">' + nodes + ways + route(1, "10", 1, 1, 2) + route(2, "8", 3, 4, 2)
                       + "</osm>", encoding="utf-8")
    tracks, stops = build.read_pbf(extract, lambda _message: None)
    assert {code: list(ways) for code, ways in tracks.items()} == {"10": [1]}     # not Rio's, nor the platform
    assert [stop[:2] for stop in stops] == [("10", "Parada 1"), ("10", "Juventus - Mooca"), ("10", "Tamanduateí")]


# ---- the situation page --------------------------------------------------------------------------

def test_the_page_gives_the_situation_of_the_metro_lines():
    lines = trilhos.parse_status(PAGE)
    assert tuple(lines) == trilhos.STATUS_LINES
    assert lines["1"]["text"] == "Operação Normal" and lines["1"]["detail"] == ""
    assert lines["1"]["kind"] == trilhos.NORMAL and len(lines["1"]["updated"]) == 11     # "30/12 17:29"
    assert lines["17"]["detail"].startswith("Operação transitória das 6h")
    slow = trilhos.parse_status(SLOW)["3"]
    assert (slow["text"], slow["kind"], slow["colour"]) == ("Velocidade Reduzida", "", "#ffd600")
    assert trilhos.situation_kind("Operação Encerrada") == trilhos.CLOSED
    with pytest.raises(ValueError):
        trilhos.parse_status(b"<html>another page</html>")


# ---- the download --------------------------------------------------------------------------------

def test_the_network_is_asked_once_a_week_and_the_situation_each_time(layer, monkeypatch):
    asked = []

    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        asked.append(url)
        return 200, PAGE if url == trilhos.STATUS_URL else decode_body(_file(), {}), {}

    monkeypatch.setattr(trilhos.roads, "_latest_asset", lambda name: f"https://x/{name}")
    monkeypatch.setattr(trilhos, "get", fake_get)
    layer.fetch()
    layer.fetch()
    network = f"https://x/{rail_format.ASSET_NAME}"
    assert asked == [network, trilhos.STATUS_URL, trilhos.STATUS_URL]
    assert store.read_bytes(layer.network_file())[:2] == rail_format.GZIP_MAGIC
    layer.reload()
    assert layer.situation("1")["text"] == "Operação Normal"
    layer.shown = False
    assert not layer.is_due()


def test_a_failed_page_keeps_the_network_and_the_last_reading_until_it_is_old(layer, monkeypatch):
    _loaded(layer)

    def fails(*_args, **_kwargs):
        raise SourceError("HTTP 503")

    monkeypatch.setattr(trilhos, "get", fails)
    layer.fetch()                                       # not an error of the layer
    layer.reload()
    assert layer.situation("1") and not layer.has_problem()
    _loaded(layer, age=trilhos.STATUS_MAX_AGE + 1)
    assert layer.situation("1") is None and layer.render(FAR).line_layers
    layer.network_file().unlink()
    monkeypatch.setattr(trilhos.roads, "_latest_asset", fails)
    with pytest.raises(SourceError, match="rail network"):
        layer.fetch()


# ---- drawing and clicks ----------------------------------------------------------------------------

def test_the_lines_have_their_colours_and_the_stations_show_from_zoom_128(layer):
    _loaded(layer)
    far = layer.render(FAR)
    assert [colour for _lines, colour in far.line_layers] == [trilhos.LINES[code][1] for code in ("1", "3", "10")]
    assert not far.markers
    near = layer.render(NEAR).markers
    assert {marker.glyph for marker in near if marker.glyph} == {trilhos.STATION_MARK}
    assert not any(marker.label for marker in near)
    assert {"Sé", "Brás"} <= {marker.label for marker in layer.render(CLOSE).markers}


def test_a_click_selects_the_station_first_then_the_line(layer):
    _loaded(layer)
    layer.render(NEAR)

    def hit(lon, lat):
        return [item["name"] for _distance, item in layer.hit_test_all(*NEAR.to_cell(lon, lat), radius=1)]

    assert hit(-46.63, -23.55) == ["Sé"]
    assert hit(-46.70, -23.55) == ["3 Vermelha"]
    assert hit(-46.63, -23.50) == ["1 Azul"]
    assert hit(-46.70, -23.50) == []


def test_the_selected_line_is_drawn_first_and_kept_by_a_reload(layer):
    _loaded(layer)
    layer.selected = next(line for line in layer._lines if line["code"] == "3")
    assert layer.render(FAR).line_layers[0][1] == trilhos.LINES["3"][1]
    layer.reload()
    assert layer.selected["code"] == "3"


# ---- legend and info box -----------------------------------------------------------------------------

def test_the_box_of_a_line_and_of_a_station(layer):
    _loaded(layer, SLOW)
    layer.selected = next(line for line in layer._lines if line["code"] == "3")
    rows = dict(layer.info_rows())
    assert layer.info_title == "LINE" and rows["LINE"] == "3 Vermelha" and rows["OPERATOR"] == "Metrô"
    assert rows["SITUATION"] == "Velocidade Reduzida" and rows["SITUATION"].color == "#ffd600"
    assert rows["STATIONS"] == "2" and rows["SOURCE"] == "OpenStreetMap · Metrô"
    layer.selected = next(line for line in layer._lines if line["code"] == "10")
    assert dict(layer.info_rows())["SITUATION"] == "no open source"
    layer.selected = next(station for station in layer._stations if station["name"] == "Brás")
    assert layer.info_title == "STATION"
    assert [value for label, value in layer.info_rows() if label == "LINE"] == [
        "3 Vermelha · Velocidade Reduzida", "10 Turquesa"]
    layer.selected = next(line for line in layer._lines if line["code"] == "10")
    with testing.in_language("pt_BR"):
        assert ("SITUAÇÃO", "sem fonte aberta") in layer.info_rows()


def test_the_legend_names_the_lines_in_trouble_and_only_them(layer):
    _loaded(layer)
    assert _texts(layer) == ["1", "3", "10"]
    _loaded(layer, SLOW)
    assert _texts(layer) == ["1 Azul: Velocidade Reduzida", "3 Vermelha: Velocidade Reduzida", "1", "3", "10"]
    layer.render(FAR)
    assert layer.credits() == ["Line situation: Metrô (metro.sp.gov.br)"]
    _loaded(layer, SLOW, age=trilhos.STATUS_MAX_AGE + 1)
    assert _texts(layer) == ["1", "3", "10"] and layer.credits() == []


def test_a_name_without_room_beside_its_mark_goes_below_or_above_and_covers_no_mark():
    """Pinheiros, nine cells from Faria Lima, on the same row (#88)."""
    view = View(-46.7, -23.56, 1024, 160, 50)

    def place(name, x, y):
        return {"key": name, "name": name, "lon": view.origin_lon + (x + 0.5) * view.lon_span / view.width,
                "lat": view.origin_lat - (y + 0.5) * view.lat_span / view.height}

    def names(places, selected=None):
        markers = network.place_marks(view, places, "#fff", "●", 128, 512, selected)
        return {marker.label: marker.y for marker in markers if marker.label}

    pair = [place("Faria Lima", 49, 20), place("Pinheiros", 40, 20)]
    assert names(pair) == {"Faria Lima": 20, "Pinheiros": 21}
    assert names(pair + [place("Below", 45, 21)]) == {"Faria Lima": 20, "Pinheiros": 19, "Below": 21}
    crowded = pair + [place("Below", 45, 21), place("Above", 45, 19)]
    assert "Pinheiros" not in names(crowded) and names(crowded, "Pinheiros")["Pinheiros"] == 20
