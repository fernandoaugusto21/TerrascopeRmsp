"""GeoSampa's detention reservoirs (#45): reading the recorded WFS answer, the cache, the marks and
names by zoom, a click inside a reservoir, the info box and the legend."""

from __future__ import annotations

import json
import pathlib

import pytest

from terrascope import testing
from terrascope.api import View

from terrascope_rmsp import store
from terrascope_rmsp.sources import piscinoes
from terrascope_br_core.net import SourceError

ANSWER = (pathlib.Path(__file__).parent / "data" / "geosampa_piscinoes.json").read_bytes()
RMSP = View(-46.63, -23.55, 96, 160, 50)


@pytest.fixture
def layer():
    made = piscinoes.DetentionReservoirsLayer()
    made.enabled = True
    made.shown = True
    yield made
    store.path("geosampa", "piscinoes.json").unlink(missing_ok=True)


def _fetch(layer, monkeypatch, answer=(200, ANSWER, {})):
    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        assert url == piscinoes.WFS_URL
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(piscinoes, "get", fake_get)
    layer.fetch()
    layer.reload()


def _reservoir(layer, name):
    return next(item for item in layer.items if item["name"] == name)


def test_the_answer_gives_72_reservoirs_with_their_fields():
    reservoirs = piscinoes.parse_reservoirs(ANSWER)
    assert len(reservoirs) == 72
    first = reservoirs[0]
    assert (first["name"], first["code"], first["volume"]) == ("Diogenes", "RCL-1", 2000.0)
    assert (first["stream"], first["basin"], first["subprefeitura"]) == ("Cemiterio da Lapa", "Pinheiros", "Lapa")
    assert (first["managed_by"], first["real_time"], first["built"], first["updated"]) == (
        "Prefeitura", False, "2019", "2026-07-01")
    assert sum(item["real_time"] for item in reservoirs) == 58
    assert sum(item["managed_by"] == "Estado" for item in reservoirs) == 12


def test_a_feature_without_a_ring_is_left_out_and_a_bad_answer_refused():
    body = json.dumps({"features": [{"geometry": {"type": "Point", "coordinates": [0, 0]}, "properties": {}},
                                    "not a feature"]}).encode()
    assert piscinoes.parse_reservoirs(body) == []
    for bad in (b"[]", b"not json", b'{"features": 5}'):
        with pytest.raises(ValueError):
            piscinoes.parse_reservoirs(bad)


def test_a_failing_geosampa_keeps_the_last_copy(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    with pytest.raises(SourceError):
        _fetch(layer, monkeypatch, SourceError("HTTP 503"))
    assert len(layer.items) == 72


def test_an_answer_with_no_reservoir_is_an_error(layer, monkeypatch):
    with pytest.raises(SourceError):
        _fetch(layer, monkeypatch, (200, b'{"features": []}', {}))


def test_nothing_is_asked_while_the_layer_is_off(layer):
    layer.shown = False
    assert not layer.is_due()


def test_outlines_always_marks_from_zoom_128_names_from_1024(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    wide = layer.render(RMSP)
    assert wide.lines and not wide.markers
    item = _reservoir(layer, "Diogenes")
    city = layer.render(View(item["lon"], item["lat"], 256, 120, 40))
    assert any(marker.glyph == piscinoes.MARK for marker in city.markers)
    assert not any(marker.label for marker in city.markers)
    close = layer.render(View(item["lon"], item["lat"], 1024, 120, 40))
    assert "Diogenes" in [marker.label for marker in close.markers if marker.label]


def test_a_click_inside_a_reservoir_selects_it_and_the_box_shows_its_fields(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    # The biggest reservoir, so the centre of the middle cell falls inside it at zoom 4096.
    item = max(layer.items, key=lambda item: sum((ring.max_lon - ring.min_lon) * (ring.max_lat - ring.min_lat)
                                                 for ring in item["rings"]))
    layer.render(View(item["lon"], item["lat"], 4096, 120, 40))
    layer.last_markers = []                        # only the inside of the ring answers
    hits = layer.hit_test_all(60, 20)
    assert [hit[1]["code"] for hit in hits] == [item["code"]]
    layer.selected = _reservoir(layer, "Diogenes")
    rows = dict(layer.info_rows())
    assert rows["RESERVOIR"] == "Diogenes" and rows["VOLUME"] == "2,000\u00a0m³"
    assert rows["RUN BY"] == "City of São Paulo" and rows["REAL TIME"] == "not monitored"
    assert rows["SOURCE"] == "GeoSampa"
    with testing.in_language("pt_BR"):
        rows = dict(layer.info_rows())
        assert rows["VOLUME"] == "2.000\u00a0m³" and rows["GESTÃO"] == "Prefeitura de São Paulo"


def test_the_legend_and_the_credit(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    title, entry = layer.legend_lines()
    assert title.text == "Sanitation · detention reservoirs (GeoSampa)"
    assert title.action == "geosampa_piscinoes.toggle"
    assert [item[2] for item in entry.legend_items] == ["detention reservoir"]
    assert layer.credits() == []
    layer.render(RMSP)
    assert layer.credits() == ["GeoSampa (CC BY-SA 4.0), City of São Paulo"]
