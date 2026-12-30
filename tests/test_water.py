"""The water bodies of the supply systems (#75): the file format, the generator's shapes and rivers,
the download beside the volumes, and what the reservoirs layer draws, names and selects with them."""

from __future__ import annotations

import gzip
import importlib.util
import io
import pathlib

import numpy as np
import pytest

from terrascope import testing
from terrascope.api import View
from terrascope_br_core.net import SourceError, decode_body

from terrascope_rmsp import store, water_format
from terrascope_rmsp.sources import mananciais

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLOSE = View(-46.70, -23.75, 512, 160, 50)
FAR = View(-46.70, -23.75, 96, 160, 50)
SYSTEMS = [
    {"id": 66, "key": "mananciais-66", "name": "Guarapiranga", "dam": "Barragem Guarapiranga", "volume": 81.8,
     "volume_hm3": 140.0, "change": -0.2, "lat": -23.6715, "lon": -46.7273},
    {"id": 68, "key": "mananciais-68", "name": "Rio Grande", "dam": "Barragem Rio Grande", "volume": 30.0,
     "volume_hm3": 30.0, "change": 0.3, "lat": -23.7692, "lon": -46.5332},
]


def _generator():
    spec = importlib.util.spec_from_file_location("build_water", ROOT / "packaging" / "roads" / "build_water.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _box(west, south, east, north):
    return np.array([(west, south), (east, south), (east, north), (west, north), (west, south)])


def _flat(points):
    return [int(round(value * water_format.SCALE)) for point in points for value in point]


def _reservoir(system, number, name, counted, *rings):
    west, south, east, north = *rings[0].min(axis=0), *rings[0].max(axis=0)
    return {"system": system, "id": number, "name": name, "counted": counted,
            "lon": _flat([((west + east) / 2, 0)])[0], "lat": _flat([(0, (south + north) / 2)])[1],
            "rings": [_flat(ring) for ring in rings]}


def _document():
    return {
        "built": "2026-12-29T00:00:00Z", "built_epoch": 1798502400,
        "reservoirs": [
            # The name of the first is its system's; the island is dry land.
            _reservoir(66, 15, "Guarapiranga", True, _box(-46.78, -23.78, -46.72, -23.68),
                       _box(-46.76, -23.76, -46.74, -23.74)),
            _reservoir(66, 17, "Billings", False, _box(-46.68, -23.80, -46.58, -23.74)),
        ],
        "rivers": [{"system": 66, "name": "Rio Embu-Guaçu", "xy": _flat([(-46.75, -23.85), (-46.75, -23.78)])}],
    }


def _file(document=None) -> bytes:
    buffer = io.BytesIO()
    water_format.write(buffer, document or _document())
    return buffer.getvalue()


@pytest.fixture
def layer():
    made = mananciais.SabespReservoirsLayer()
    made.enabled = made.shown = True
    yield made
    for name in ("mananciais.json", "mananciais_sistemas.json", water_format.ASSET_NAME):
        store.path("sabesp", name).unlink(missing_ok=True)


def _loaded(layer, document=None):
    """The layer with SYSTEMS as the day's figures and the made-up file in the cache."""
    store.write_bytes(layer.water_file(), _file(document))
    layer.reload()
    layer.items = [dict(system) for system in SYSTEMS]
    return layer


def _colours(layer, view):
    return [colour for _lines, colour in layer.render(view).line_layers]


# ---- the file --------------------------------------------------------------------------------

def test_the_file_reads_back_and_a_bad_one_is_refused():
    document = water_format.read(_file())
    assert document["format"] == water_format.FORMAT and len(document["reservoirs"]) == 2
    assert water_format.read(gzip.decompress(_file())) == document          # as the download hands it over
    with pytest.raises(ValueError):
        water_format.read(b"<html>")
    for part, field, value in (("reservoirs", "rings", []), ("reservoirs", "counted", None),
                               ("reservoirs", "lon", 1.5), ("rivers", "xy", [1, 2]), ("rivers", "system", None)):
        broken = _document()
        broken[part][0][field] = value
        with pytest.raises(ValueError):
            _file(broken)
    with pytest.raises(ValueError):
        _file(dict(_document(), reservoirs=[]))


# ---- the generator -----------------------------------------------------------------------------

def test_the_table_names_each_reservoir_once_and_places_its_points():
    build = _generator()
    ids = [(system, number) for system, number, *_rest in build.RESERVOIRS]
    assert len(set(ids)) == len(ids) and {system for system, _number in ids} == {64, 65, 66, 67, 68, 69, 72}
    assert len(build.wanted_points()) == sum(len(row[4]) for row in build.RESERVOIRS)
    outside = {row[2] for row in build.RESERVOIRS if not row[3]}
    assert outside == {"Jaguari (PBS)", "Capivari", "Billings", "Cachoeira da Graça"}


def test_a_river_belongs_to_the_systems_whose_box_it_crosses():
    build = _generator()
    assert build.rivers_of("Rio Capivari", np.array([(-46.72, -23.93), (-46.70, -23.95)])) == [66]
    assert build.rivers_of("Rio Capivari", np.array([(-47.10, -23.00), (-47.12, -23.01)])) == []   # Campinas
    assert build.rivers_of("Rio Sem Nome", np.array([(-46.72, -23.93)])) == []


def test_the_document_has_every_reservoir_with_its_islands_and_the_rivers():
    build = _generator()
    parts = {point: [_box(point[0] - 0.01, point[1] - 0.01, point[0] + 0.01, point[1] + 0.01)]
             for point in build.wanted_points()}
    billings = (-46.6330, -23.7701)
    parts[billings] += [_box(-46.635, -23.775, -46.631, -23.771), _box(-46.6400, -23.7700, -46.6399, -23.7699)]
    log = []
    rivers = [(9, 66, "Rio Pinheiros", np.array([(-46.70, -23.60), (-46.70, -23.55), (-46.70, -23.53)]))]
    document = build.build_document(parts, rivers, log.append)
    water_format.validate(dict(document, format=water_format.FORMAT, version=water_format.VERSION, built_epoch=1))
    found = {item["name"]: item for item in document["reservoirs"]}
    assert len(found) == len(build.RESERVOIRS)
    assert len(found["Billings"]["rings"]) == 3                      # two parts and the larger island
    assert len(found["Pedro Beicht"]["rings"][0]) == 10     # a closed square
    river, = document["rivers"]
    assert river["name"] == "Rio Pinheiros" and len(river["xy"]) == 4      # the middle point was on the line
    assert "river not found: Rio Tietê (system 65)" in log


def test_a_river_stops_at_the_water():
    build = _generator()
    lake = _box(-46.62, -23.62, -46.60, -23.60)
    river = np.array([(-46.65, -23.61), (-46.63, -23.61), (-46.615, -23.61), (-46.61, -23.61), (-46.605, -23.61),
                      (-46.59, -23.61)])
    before, after = build.outside_water(river, [lake])
    assert before.tolist() == river[:3].tolist() and after.tolist() == river[4:].tolist()
    assert build.outside_water(river[2:5], [lake]) == []
    whole, = build.outside_water(river, [])
    assert whole.tolist() == river.tolist()


def test_two_points_in_one_part_draw_it_once():
    build = _generator()
    parts = {point: [_box(point[0] - 0.01, point[1] - 0.01, point[0] + 0.01, point[1] + 0.01)]
             for point in build.wanted_points()}
    west, north = (-46.4078, -22.9851), (-46.4234, -22.9284)
    parts[west] = parts[north] = [_box(-46.45, -23.0, -46.40, -22.9)]
    document = build.build_document(parts, [], lambda _message: None)
    assert len(document["reservoirs"][0]["rings"]) == 1


def test_a_missing_reservoir_stops_the_build():
    build = _generator()
    with pytest.raises(SystemExit, match="Taiaçupeba"):
        build.build_document({}, [], lambda _message: None)


def test_the_generator_reads_areas_and_rivers_of_an_extract(tmp_path, monkeypatch):
    pytest.importorskip("osmium")
    build = _generator()
    monkeypatch.setattr(build, "RESERVOIRS", ((66, 17, "Billings", False, ((-46.60, -23.80),)),))
    corners = [(-46.62, -23.82), (-46.58, -23.82), (-46.58, -23.78), (-46.62, -23.78)]
    island = [(-46.615, -23.815), (-46.610, -23.815), (-46.610, -23.810), (-46.615, -23.810)]
    river = [(-46.70, -23.60), (-46.70, -23.55)]
    far = [(-46.70, -22.60), (-46.70, -22.55)]
    nodes = "".join(f'<node id="{i}" version="1" lon="{lon}" lat="{lat}"/>'
                    for i, (lon, lat) in enumerate(corners + island + river + far, 1))

    def way(number, refs, *tags):
        return (f'<way id="{number}" version="1">' + "".join(f'<nd ref="{ref}"/>' for ref in refs)
                + "".join(f'<tag k="{k}" v="{v}"/>' for k, v in tags) + "</way>")

    extract = tmp_path / "small.osm"
    extract.write_text(
        '<osm version="0.6">' + nodes + way(1, (1, 2, 3, 4, 1)) + way(2, (5, 6, 7, 8, 5))
        + way(3, (9, 10), ("waterway", "river"), ("name", "Rio Pinheiros"))
        + way(4, (11, 12), ("waterway", "river"), ("name", "Rio Pinheiros"))
        + '<relation id="1" version="1"><member type="way" ref="1" role="outer"/>'
          '<member type="way" ref="2" role="inner"/><tag k="type" v="multipolygon"/>'
          '<tag k="natural" v="water"/></relation></osm>', encoding="utf-8")
    parts, rivers = build.read_pbf(extract, lambda _message: None)
    (shore, hole), = parts.values()
    assert build.area_km2(shore) > build.area_km2(hole) > 0
    assert [(way_id, system, name) for way_id, system, name, _points in rivers] == [(3, 66, "Rio Pinheiros")]


# ---- the download --------------------------------------------------------------------------------

def test_the_file_is_asked_once_a_week_and_kept_as_gzip(layer, monkeypatch):
    asked = []

    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        asked.append(url)
        return 200, decode_body(_file(), {}), {}        # as the real get(): the gzip undone

    monkeypatch.setattr(mananciais.roads, "_latest_asset", lambda name: f"https://x/{name}")
    monkeypatch.setattr(mananciais, "get", fake_get)
    layer._refresh_water()
    layer._refresh_water()
    assert asked == [f"https://x/{water_format.ASSET_NAME}"]
    assert store.read_bytes(layer.water_file())[:2] == water_format.GZIP_MAGIC


def test_without_the_file_the_layer_is_the_marks_alone(layer, monkeypatch):
    def no_release(_name):
        raise SourceError("no release has it")

    monkeypatch.setattr(mananciais.roads, "_latest_asset", no_release)
    layer._refresh_water()                              # not an error of the layer: the volumes are there
    layer.reload()
    layer.items = [dict(system) for system in SYSTEMS]
    render = layer.render(CLOSE)
    assert not render.line_layers and any(marker.glyph == mananciais.MARK for marker in render.markers)
    assert len(layer.legend_lines()) == 2 and "OpenStreetMap" not in layer.credits()


# ---- drawing, names, clicks ------------------------------------------------------------------------

def test_the_outlines_take_the_colour_of_the_volume_and_the_rest_is_grey_or_dark(layer):
    blue = mananciais.band_color(81.8)
    _loaded(layer)
    assert _colours(layer, FAR) == [blue, mananciais.NO_DATA_COLOR, mananciais.mix(blue, "#000000", 0.45)]
    drawn_cells = [set((x, y) for y, row in enumerate(lines) for x, char in enumerate(row) if char != "\u2800")
                   for lines, _colour in layer.render(FAR).line_layers]
    assert all(drawn_cells) and not drawn_cells[0] & drawn_cells[2]          # one colour a cell
    layer.items[0]["volume"] = 10.0
    layer.reload()
    layer.items = [dict(SYSTEMS[0], volume=10.0)]
    assert _colours(layer, FAR)[0] == mananciais.band_color(10.0)
    assert "OpenStreetMap" in layer.credits()


def test_the_selected_system_is_brighter(layer):
    _loaded(layer)
    before = _colours(layer, FAR)
    layer.selected = layer.items[0]
    after = _colours(layer, FAR)
    assert after[0] == mananciais.mix(before[0], "#ffffff", 0.5) and after[2] == before[0]
    layer.selected = layer.items[1]                     # another system: this one as before
    assert _colours(layer, FAR) == before


def test_the_names_show_when_zoomed_in_and_leave_room_for_the_systems(layer):
    _loaded(layer)

    def names(view):
        return [marker.label for marker in layer.render(view).markers if marker.label]

    assert "Billings" not in names(FAR)
    close = names(CLOSE)
    assert "Billings" in close
    assert "Guarapiranga" not in close                  # its system's label is already there
    billings = next(marker for marker in layer.render(CLOSE).markers if marker.label == "Billings")
    assert billings.color == mananciais.NO_DATA_COLOR and billings.item["name"] == "Guarapiranga"
    # The dam's label where the name would go: the name gives way.
    layer.items[0].update(lon=-46.632, lat=-23.77)
    assert "Billings" not in names(CLOSE)


def test_a_click_on_the_water_selects_its_system_and_one_on_an_island_does_not(layer):
    _loaded(layer)
    layer.render(CLOSE)

    def hit(lon, lat):
        return [item["name"] for _distance, item in layer.hit_test_all(*CLOSE.to_cell(lon, lat), radius=1)]

    assert hit(-46.60, -23.78) == ["Guarapiranga"]      # Billings is of its system
    assert hit(-46.73, -23.75) == ["Guarapiranga"]
    assert hit(-46.75, -23.75) == []                    # the island
    assert hit(-46.70, -23.72) == []                    # land


def test_the_legend_says_what_grey_is_and_the_change_row_has_its_colour(layer):
    _loaded(layer)
    layer.render(FAR)
    assert [item[2] for item in layer._legend_grey()] == ["not in the system's volume"]
    layer.selected = layer.items[0]
    assert dict(layer.info_rows())["CHANGE"].color == mananciais.FALL[1]
    layer.selected = layer.items[1]
    assert dict(layer.info_rows())["CHANGE"].color == mananciais.RISE[1]
    with testing.in_language("pt_BR"):
        assert [item[2] for item in layer._legend_grey()] == ["fora do volume do sistema"]
