"""The BR layers leave their legend lines out while they draw nothing in the view (legend_visible), keep
them for a message, keep the title line and the colour key of a layer with its own switch (the key follows the switch alone, #42), and the radar's legend is a dBZ key of its colour bar."""

import json
import time
from pathlib import Path

import pytest

from terrascope import testing
from terrascope.api import View
from terrascope_rmsp import roads_format as fmt
from terrascope_rmsp import store
from terrascope_rmsp.sources import chuva_online as radar
from terrascope_rmsp.sources import roads

DATA = Path(__file__).parent / "data"
SAO_PAULO_VIEW = View(-46.7, -23.56, 16.0, 182, 50)
FAR_VIEW = View(-60.0, 5.0, 64.0, 182, 50)   # over the north of the Amazon, far from every sample
RAIN = (DATA / "chuva_loop10.png").read_bytes()


@pytest.fixture
def folders(tmp_path, monkeypatch):
    testing.patch_core(monkeypatch, cache_dir=tmp_path / "cache")
    testing.patch_core(monkeypatch, config_dir=tmp_path / "config")
    return tmp_path


def test_a_switched_off_layer_keeps_its_line_to_switch_it_back(folders):
    layer = roads.RoadsLayer()
    layer.shown = False
    layer.render(SAO_PAULO_VIEW)
    assert layer.legend_visible() is True


def test_the_roads_keep_their_switch_and_their_classes_with_no_road_in_view(folders):
    layer = roads.RoadsLayer()
    layer.enabled = True
    layer.shown = True
    store.write_bytes(store.path("viario", roads.FILE_NAME), _road_file(folders))
    layer.reload()
    layer.render(SAO_PAULO_VIEW)
    assert layer.legend_visible() is True
    assert len(layer.legend_lines()) > 1                  # title with its switch, then the classes
    near = layer.legend_lines()
    layer.render(FAR_VIEW)
    # #42: nothing in view changes nothing in the legend: the title with its switch (it can be
    # switched off from here) and the classes, which follow the switch alone.
    assert layer.legend_visible() is True
    assert layer.legend_lines() == near
    assert near[0].action == roads.RoadsLayer.switch_action and near[0].choice_index == 0


def _road_file(tmp_path):
    import numpy as np

    from terrascope_rmsp.roads_format import Polylines, write
    line = np.asarray([(-46.70, -23.55), (-46.55, -23.55)])
    polylines = {}
    for name, _tags, _zoom in fmt.CLASSES:
        for index in fmt.ranges_of_class(name):
            if name == "motorway":
                xy = np.rint(line * fmt.SCALE).astype(np.int32)
                polylines[(name, index)] = Polylines(xy, np.array([0, len(xy)], dtype=np.int32))
            else:
                polylines[(name, index)] = Polylines(np.zeros((0, 2), dtype=np.int32), np.zeros(1, dtype=np.int32))
    target = tmp_path / "roads-visible.npz"
    write(target, polylines, {"built": "2026-11-22T00:00:00Z", "built_epoch": int(time.time())})
    return target.read_bytes()


# ---- the radar -----------------------------------------------------------------------

def _radar(folders, frame, epoch):
    radar._decoded.clear()                                # decoded frames are kept by file name
    store.write_bytes(radar._frame_file(epoch), frame)
    store.write_bytes(store.path("chuva_online", "frames.json"), json.dumps({
        "version": radar.MANIFEST_VERSION, "fetched": time.time(), "slots": {}, "frames": [epoch],
    }).encode("utf-8"))
    layer = radar.RadarLayer()
    layer.enabled = True
    layer.reload()
    return layer


def test_the_radar_keeps_its_switch_and_its_key_on_a_frame_with_no_rain_in_view(folders):
    rainy = _radar(folders, RAIN, int(time.time()) - 60)
    rainy.render(SAO_PAULO_VIEW)
    assert rainy.legend_visible() is True
    dry = _radar(folders, _blank_png(), int(time.time()) - 120)
    assert len(rainy.legend_lines()) > 1                  # title with its switch, then the dBZ key
    dry.render(SAO_PAULO_VIEW)
    assert dry.legend_visible() is True and not dry.drawn
    # #42: a dry frame of the loop keeps the key, so the legend keeps its height while it plays.
    assert dry.legend_lines() == rainy.legend_lines()
    assert dry.legend_lines()[0].action == radar.RadarLayer.switch_action


def _blank_png() -> bytes:
    import io

    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGBA", (1000, 1000), (0, 0, 0, 0)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_the_radar_key_is_the_colour_bar_in_dbz():
    key = radar.RadarLayer().legend_key()
    assert [label for _glyph, _colour, label in key] == ["10", "20", "30", "40", "50+ dBZ"]
    assert [colour for _glyph, colour, _label in key] == [radar.display_colour(band) for band in (1, 11, 21, 31, 41)]
