"""Regression tests for the BRASIL fixes: the municipality download gate, the live
legend, the cache and network edge cases, and the antimeridian and parse caching."""

import http.client
import json
import time
from pathlib import Path

import pytest

from terrascope.core import config
from terrascope.core.view import View
from terrascope_br_core import store as core_store
from terrascope_rmsp import store
from terrascope_br_core.net import SourceError
from terrascope_rmsp.sources import chuva_online, spaguas
from terrascope_br_core.sources import ibge

DATA = Path(__file__).parent / "data"


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    return tmp_path


# ---- 21: the municipality layer asks for its download from a real build() ----


# ---- 22 and 23: the legend reflects the state now, without a reload ---------


# ---- 24: no cache file means "no data yet", not an English error -------------


# ---- 25: a damaged or partly wrong municipality file --------------------------

def test_a_damaged_municipality_file_is_removed_and_the_gauges_still_show(cache):
    file = core_store.path("ibge", ibge.NAMES_FILE)     # TerrascopeBrCore keeps the IBGE files
    core_store.write_bytes(file, b'{"not": "a list"}')
    assert ibge.municipality_names() == {}
    assert not file.exists()
    layer = spaguas.RainGaugeLayer()
    layer.reload()                                  # no exception, the readings still parse
    assert layer.read_error == ""


# ---- 26: a cut connection is a SourceError, not a crash ----------------------

class _Cut:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    headers = {}
    status = 200

    def read(self, *_):
        raise http.client.IncompleteRead(b"partial")


# ---- 27: unchanged frames are a success --------------------------------------

def test_unchanged_frames_and_one_failure_is_not_a_failed_fetch(cache, monkeypatch):
    layer = chuva_online.RadarLayer()
    epoch = int(time.time())
    store.write_bytes(chuva_online._frame_file(epoch), (DATA / "chuva_loop10.png").read_bytes())
    store.write_bytes(layer.stamp_file(), json.dumps({
        "version": chuva_online.MANIFEST_VERSION, "fetched": time.time(),
        "slots": {"1": epoch}, "frames": [epoch],
    }).encode())

    def answer(url, timeout, **kwargs):
        if url.endswith("_1.png"):
            return 304, b"", {}
        raise SourceError("TimeoutError: timed out")

    monkeypatch.setattr(chuva_online, "get", answer)
    layer.fetch()  # must not raise: the current frame is still there


# ---- 28: the view can cross the antimeridian ----------------------------------


def test_radar_cells_are_found_when_the_view_is_centred_past_180():
    rgb, mask = chuva_online.decode_frame((DATA / "chuva_loop10.png").read_bytes())
    # 313.3 east is -46.7: the same place as the radar box, seen across the antimeridian.
    cells = chuva_online.cell_colours(rgb, mask, View(313.3, -23.56, 16.0, 182, 50))
    assert cells


# ---- 29: parsed cache files are reused while unchanged -----------------------

