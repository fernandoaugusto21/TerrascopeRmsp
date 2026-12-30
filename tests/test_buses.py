"""GeoSampa's bus corridors and terminals (#47): reading the recorded answers, the cache, the marks, the
clicks, the legend and the info box."""

from __future__ import annotations

import pathlib

import pytest

from terrascope import testing
from terrascope.api import View

from terrascope_rmsp.sources import onibus
from terrascope_br_core.net import SourceError

DATA = pathlib.Path(__file__).parent / "data"
CORRIDORS = (DATA / "geosampa_corredores.json").read_bytes()
TERMINALS = (DATA / "geosampa_terminais.json").read_bytes()
FAR, NEAR, CLOSE = (View(-46.63, -23.55, zoom, 160, 50) for zoom in (96, 256, 1024))


@pytest.fixture
def layer(monkeypatch):
    made = onibus.BusLayer()
    made.enabled = made.shown = True
    answers = {onibus.CORRIDORS_URL: CORRIDORS, onibus.TERMINALS_URL: TERMINALS}
    monkeypatch.setattr(onibus, "get", lambda url, timeout, min_gap=1.0: (200, answers[url], {}))
    made.answers = answers
    made.fetch()
    made.reload()
    yield made
    made.stamp_file().unlink(missing_ok=True)


def test_the_answers_give_the_corridors_and_terminals():
    corridors = onibus.parse_corridors(CORRIDORS)
    assert len(corridors) == 26 and sum(len(corridor["paths"]) for corridor in corridors) == 45
    assert sum(corridor["metro"] for corridor in corridors) == 10
    assert [corridor["name"] for corridor in corridors if not corridor["running"]] == [
        "EMTU Alto Tiete", "EMTU Alto Tiete", "EMTU Itapevi - São Paulo", "EMTU BRT ABC Paulista"]
    terminals = onibus.parse_terminals(TERMINALS)
    assert len(terminals) == 50 and {terminal["kind"] for terminal in terminals} == {"URBANO", "EMTU", "RODOVIARIO"}
    for bad in (b"[]", b"not json", b'{"features": 5}'):
        with pytest.raises(ValueError):
            onibus.parse_corridors(bad)


def test_a_bad_answer_keeps_the_last_copy(layer):
    layer.answers[onibus.TERMINALS_URL] = b'{"features": []}'
    with pytest.raises(SourceError):
        layer.fetch()
    layer.reload()
    assert len(layer._terminals) == 50 and not layer.has_problem()
    layer.shown = False
    assert not layer.is_due()


def test_the_corridors_always_show_the_terminals_from_zoom_128(layer):
    far = layer.render(FAR)
    assert {colour for _lines, colour in far.line_layers} == {
        onibus.CITY_COLOUR, onibus.METRO_COLOUR, onibus.PLANNED_COLOUR}
    assert not far.markers
    near = layer.render(NEAR).markers
    assert near and not any(marker.label for marker in near)
    assert any(marker.label for marker in layer.render(CLOSE).markers)
    assert layer.credits() == ["GeoSampa (CC BY-SA 4.0), City of São Paulo"]


def test_a_click_selects_a_terminal_or_a_corridor_and_the_box_shows_it(layer):
    terminal = next(item for item in layer._terminals if item["name"] == "Term. Capelinha")
    view = View(terminal["lon"], terminal["lat"], 1024, 160, 50)
    layer.render(view)
    (_distance, found), = layer.hit_test_all(*view.to_cell(terminal["lon"], terminal["lat"]), radius=1)
    layer.selected = found
    rows = dict(layer.info_rows())
    assert layer.info_title == "BUS TERMINAL" and rows["NAME"] == "Term. Capelinha" and rows["KIND"] == "city buses"

    corridor = next(item for item in layer._corridors if item["name"] == "EMTU ABD" and "Jabaquara" in item["note"])
    lon, lat = corridor["paths"][0][len(corridor["paths"][0]) // 2]
    view = View(lon, lat, 4096, 160, 50)
    layer.render(view)
    layer.last_markers = []
    (_distance, found), = layer.hit_test_all(*view.to_cell(lon, lat), radius=1)
    layer.selected = found
    rows = dict(layer.info_rows())
    assert found["name"] == "EMTU ABD" and rows["RUN BY"] == "EMTU/ARTESP" and rows["LENGTH"] == "31.0\u00a0km"
    layer.reload()
    assert layer.selected["note"] == found["note"]
    with testing.in_language("pt_BR"):
        assert dict(layer.info_rows())["EXTENSÃO"] == "31,0\u00a0km"


def test_the_legend(layer):
    title, entry = layer.legend_lines()
    assert title.action == "geosampa_onibus.toggle"
    assert [item[2] for item in entry.legend_items] == ["city", "metropolitan", "planned", "terminal"]
