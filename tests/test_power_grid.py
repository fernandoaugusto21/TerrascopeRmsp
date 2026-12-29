"""The power grid of the RMSP (#46): the file format, the generator's records and area, the
download from the newest release, the lines by voltage and zoom, the substations, a click, the
legend and the credit."""

from __future__ import annotations

import gzip
import importlib.util
import io
import json
import pathlib
import types

import numpy as np
import pytest

from terrascope_rmsp import power_format, store
from terrascope_rmsp.sources import power_grid
from terrascope.api import View
from terrascope_br_core import base
from terrascope_br_core.net import SourceError, decode_body

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _generator():
    spec = importlib.util.spec_from_file_location("build_power", ROOT / "packaging" / "roads" / "build_power.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _xy(*points):
    return [int(round(value * power_format.SCALE)) for point in points for value in point]


def _document():
    return {
        "built": "2026-12-29T00:00:00Z", "built_epoch": 1798502400,
        "lines": [
            {"class": "ehv", "kv": 345.0, "name": "LT 345 kV A", "operator": "X",
             "xy": _xy((-46.80, -23.60), (-46.40, -23.60))},
            {"class": "kv88", "kv": 88.0, "name": "", "operator": "",
             "xy": _xy((-46.60, -23.80), (-46.60, -23.40))},
        ],
        "substations": [
            {"name": "Subestação Norte", "operator": "Enel", "kv": 88.0, "kind": "distribution",
             "lon": int(-46.62 * power_format.SCALE), "lat": int(-23.55 * power_format.SCALE)},
        ],
    }


def _file(document=None) -> bytes:
    buffer = io.BytesIO()
    power_format.write(buffer, document or _document())
    return buffer.getvalue()


@pytest.fixture
def layer(monkeypatch):
    # The made-up file was built on 29/12/2026: the legend reads it a day later, not stale as it
    # would be on the clock of the day the tests run.
    monkeypatch.setattr(base, "time", types.SimpleNamespace(time=lambda: 1798502400.0 + 86400))
    made = power_grid.PowerGridLayer()
    made.enabled = True
    made.shown = True
    yield made
    store.path("energia", power_grid.FILE_NAME).unlink(missing_ok=True)


def _load(layer, monkeypatch, body=None):
    monkeypatch.setattr(power_grid.roads, "_latest_asset", lambda name: f"https://x/{name}")

    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        # As the real get(): a body that starts with the gzip magic comes back undone (#65).
        assert url == f"https://x/{power_format.ASSET_NAME}"
        return 200, decode_body(body if body is not None else _file(), {}), {}

    monkeypatch.setattr(power_grid, "get", fake_get)
    layer.fetch()
    layer.reload()


def test_voltages_and_classes():
    assert power_format.voltage_kv("345000;88000") == 345.0
    assert power_format.voltage_kv("13800") == 13.8
    assert power_format.voltage_kv("") is None and power_format.voltage_kv("high") is None
    assert [power_format.line_class(kv) for kv in (500, 345, 230, 138, 88, 34.5, None)] == [
        "ehv", "ehv", "kv230", "kv138", "kv88", None, None]
    assert power_format.classes_at(16) == ("ehv", "kv230")
    assert power_format.classes_at(96) == power_format.CLASS_NAMES


def test_the_file_reads_back_and_a_bad_file_is_refused():
    document = power_format.read(_file())
    assert document["format"] == "rmsp-energia" and len(document["lines"]) == 2
    def raw(document, version=1):
        return gzip.compress(json.dumps(dict(document, format="rmsp-energia", version=version)).encode())

    assert power_format.read(raw(_document()))["lines"]
    for bad in (b"not gzip", raw(dict(_document(), lines=[{"class": "kv13", "xy": [1, 2, 3, 4]}])),
                raw(dict(_document(), lines=[{"class": "ehv", "xy": [1, 2]}])), raw(_document(), version=2)):
        with pytest.raises(ValueError):
            power_format.read(bad)


def test_the_generator_keeps_lines_from_88_kv_and_grid_substations_inside_the_area():
    build_power = _generator()
    mask = np.zeros((10, 10), dtype=bool)
    mask[:, :5] = True                                    # the western half is inside
    bbox, cell = (0.0, 0.0, 1.0, 1.0), 0.1
    lines = {
        1: ({"power": "line", "voltage": "138000", "name": "LT 1"}, np.array([[0.1, 0.5], [0.3, 0.5]])),
        2: ({"power": "line", "voltage": "34500"}, np.array([[0.1, 0.2], [0.3, 0.2]])),       # distribution
        3: ({"power": "line"}, np.array([[0.1, 0.8], [0.3, 0.8]])),                          # no voltage
        4: ({"power": "line", "voltage": "345000"}, np.array([[0.7, 0.5], [0.9, 0.5]])),     # outside
    }
    substations = {
        "n1": ({"power": "substation", "substation": "distribution", "name": "SE A"}, 0.2, 0.5),
        "n2": ({"power": "substation", "substation": "industrial", "name": "Fábrica"}, 0.2, 0.6),
        "w3": ({"power": "substation", "substation": "transmission", "name": "SE B"}, 0.8, 0.5),   # outside
    }
    document = build_power.build_document(lines, substations, mask, bbox, cell, lambda message: None)
    assert [(line["class"], line["name"]) for line in document["lines"]] == [("kv138", "LT 1")]
    assert [station["name"] for station in document["substations"]] == ["SE A"]
    assert document["stats"]["skipped"] == {"below 88 kV": 1, "no voltage": 1, "substation industrial": 1}


def test_the_layer_downloads_the_file_of_the_newest_release_and_keeps_it_a_week(layer, monkeypatch):
    _load(layer, monkeypatch)
    assert layer.data_time == 1798502400.0
    monkeypatch.setattr(power_grid, "get", lambda *args, **kwargs: pytest.fail("asked again"))
    layer.fetch()                                         # the copy is fresh: nothing asked


def test_the_download_arrives_as_plain_json_and_is_cached_as_gzip(layer, monkeypatch):
    # The release asset is gzip; get() undoes it, so the layer gets the JSON alone (#65).
    assert decode_body(_file(), {})[:1] == b"{"
    _load(layer, monkeypatch)
    cached = store.read_bytes(store.path("energia", power_grid.FILE_NAME))
    assert cached[:2] == power_format.GZIP_MAGIC
    assert power_format.read(cached)["lines"] == power_format.read(decode_body(_file(), {}))["lines"]
    assert not layer.error and layer.data_time == 1798502400.0


def test_the_road_file_is_a_zip_that_get_leaves_alone():
    # The road layer is not hit by #65: an .npz is a zip archive, not gzip.
    buffer = io.BytesIO()
    np.savez_compressed(buffer, x=np.arange(3))
    assert buffer.getvalue()[:2] == b"PK" and decode_body(buffer.getvalue(), {}) == buffer.getvalue()


def test_an_unreadable_file_is_an_error(layer, monkeypatch):
    with pytest.raises(SourceError):
        _load(layer, monkeypatch, body=b"not a file")


def test_lines_by_voltage_and_zoom_and_the_substations(layer, monkeypatch):
    _load(layer, monkeypatch)
    wide = layer.render(View(-46.6, -23.6, 16, 160, 50))
    assert [colour for _lines, colour in wide.line_layers] == [power_grid.COLOURS["ehv"]]   # no 88 kV yet
    assert not wide.markers
    city = layer.render(View(-46.6, -23.6, 128, 160, 50))
    assert [colour for _lines, colour in city.line_layers] == [power_grid.COLOURS["ehv"], power_grid.COLOURS["kv88"]]
    close = layer.render(View(-46.62, -23.55, 1024, 120, 40))
    assert any(marker.glyph == power_grid.STATION_MARK for marker in close.markers)
    assert "Subestação Norte" in [marker.label for marker in close.markers if marker.label]


def test_a_click_on_a_substation_and_its_info_box(layer, monkeypatch):
    _load(layer, monkeypatch)
    layer.render(View(-46.62, -23.55, 1024, 120, 40))
    mark = next(marker for marker in layer.last_markers if marker.glyph == power_grid.STATION_MARK)
    hits = layer.hit_test_all(mark.x, mark.y)
    assert [hit[1]["name"] for hit in hits] == ["Subestação Norte"]
    layer.selected = hits[0][1]
    rows = dict(layer.info_rows())
    assert rows == {"NAME": "Subestação Norte", "OPERATOR": "Enel", "VOLTAGE": "88\u00a0kV",
                    "KIND": "distribution", "SOURCE": "OpenStreetMap"}


def test_the_legend_and_the_credit(layer, monkeypatch):
    _load(layer, monkeypatch)
    lines = layer.legend_lines()
    assert lines[0].text == "Energy · power grid (OpenStreetMap)" and lines[0].action == "osm_energia.toggle"
    labels = [item[2] for line in lines[1:] for item in line.legend_items]
    assert labels == ["345 kV and up", "230 kV", "138 kV", "88 kV", "substation"]
    assert layer.credit == "OpenStreetMap"          # in the tab line, as the road network's


def test_nothing_is_asked_while_the_layer_is_off(layer):
    layer.shown = False
    assert not layer.is_due()
