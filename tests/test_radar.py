"""Chuva Online frame decoding, colouring and the stale-data rule."""

import json
import math
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from terrascope import testing
from terrascope.api import View
from terrascope_rmsp import store
from terrascope_rmsp.sources import chuva_online as radar

DATA = Path(__file__).parent / "data"
SAO_PAULO_VIEW = (-46.7, -23.56, 16.0, 182, 50)


def _frame():
    return radar.decode_frame((DATA / "chuva_loop10.png").read_bytes())


def test_frame_mask_skips_the_colour_bar_and_the_date_label():
    _rgb, mask = _frame()
    assert mask.sum() > 1000
    assert not mask[:, 960:].any()  # colour bar is right of the disc
    assert not mask[:20, :].any()   # date label is at the top


def test_cell_colours_are_hex_and_saturated():
    rgb, mask = _frame()
    cells = radar.cell_colours(rgb, mask, View(*SAO_PAULO_VIEW))
    assert cells, "a view over the radar box should show rain cells"
    for colour in cells.values():
        r, g, b = int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)
        assert max(r, g, b) - min(r, g, b) >= radar.MIN_SATURATION


def test_view_outside_the_box_has_no_cells():
    rgb, mask = _frame()
    assert radar.cell_colours(rgb, mask, View(10.0, 40.0, 16.0, 182, 50)) == {}


@pytest.fixture
def cache(tmp_path, monkeypatch):
    testing.patch_core(monkeypatch, cache_dir=tmp_path)
    return tmp_path


def _layer_with_frame(epoch: int) -> radar.RadarLayer:
    """A layer whose cache holds the sample frame, stamped with `epoch`."""
    store.write_bytes(radar._frame_file(epoch), (DATA / "chuva_loop10.png").read_bytes())
    store.write_bytes(store.path("chuva_online", "frames.json"), json.dumps({
        "version": radar.MANIFEST_VERSION, "fetched": time.time(),
        "slots": {"1": epoch}, "frames": [epoch],
    }).encode("utf-8"))
    layer = radar.RadarLayer()
    layer.reload()
    return layer


def test_old_frame_is_hidden_and_announced(cache):
    layer = _layer_with_frame(int(time.time()) - 2 * 3600)
    assert not layer.build(View(*SAO_PAULO_VIEW)).bg_cells
    assert layer.status.startswith("no update since")


def test_fresh_frame_is_drawn(cache):
    layer = _layer_with_frame(int(time.time()) - 300)
    assert layer.build(View(*SAO_PAULO_VIEW)).bg_cells


# ---- levels and half cells (the detail of the core's weather radar) ---------------------

import numpy as np  # noqa: E402


def _levels():
    rgb, mask = radar.decode_frame((DATA / "chuva_loop10.png").read_bytes())
    return radar.frame_levels(rgb, mask), mask


def test_every_drawn_colour_is_a_band_of_the_colour_bar():
    levels, mask = _levels()
    assert len(radar.PALETTE) == 50                       # 10 to 60 dBZ, 1 dBZ each
    assert np.array_equal(levels > 0, mask)               # every drawn pixel has its band
    assert levels.max() <= 50


def test_a_half_cell_needs_half_of_its_points_wet_and_takes_their_mean_band():
    levels = np.zeros((10, 10), dtype=np.uint8)
    view = View(-46.735, -23.56, 16.0, 1, 1)
    full = radar.half_cell_levels(np.full((10, 10), 20, dtype=np.uint8), View(*radar_box_view()))
    assert full.shape == (2, 1) and (full == 20).all()
    sparse = levels.copy()
    sparse[0, 0] = 30                                     # one wet pixel in a hundred
    assert (radar.half_cell_levels(sparse, View(*radar_box_view())) == 0).all()
    assert radar.half_cell_levels(levels, view).shape == (2, 1)


def radar_box_view():
    """A one-cell view covering the whole radar box."""
    min_lon, min_lat, max_lon, max_lat = radar.BBOX
    lon_span = max_lon - min_lon
    zoom = 360.0 / lon_span
    return ((min_lon + max_lon) / 2, (min_lat + max_lat) / 2, zoom, 1, 1)


def test_even_halves_are_a_background_and_uneven_ones_a_half_block():
    levels = np.zeros((20, 20), dtype=np.uint8)
    levels[:10, :] = 40                                   # rain on the top half of the box only
    render = radar.radar_render(levels, View(*radar_box_view()))
    assert not render.bg_cells
    [marker] = render.markers
    assert marker.glyph == radar.HALF_BLOCK_UPPER and marker.color == radar.display_colour(40)
    assert marker.bg_color is None                        # the dry half shows the map
    levels[:, :] = 40
    render = radar.radar_render(levels, View(*radar_box_view()))
    assert render.bg_cells == {(0, 0): radar.display_colour(40)} and not render.markers
    levels[10:, :] = 12
    [marker] = radar.radar_render(levels, View(*radar_box_view())).markers
    assert (marker.color, marker.bg_color) == (radar.display_colour(40), radar.display_colour(12))


def test_bands_of_one_5_dbz_step_share_one_colour_and_make_a_background():
    # #30: one colour per step keeps the radar's colour pairs few (dark dots came from running out).
    assert len({radar.display_colour(band) for band in range(1, 51)}) == 10
    assert radar.display_colour(1) == radar.display_colour(5) == radar.PALETTE_HEX[2]
    assert radar.display_colour(6) != radar.display_colour(5)
    levels = np.zeros((20, 20), dtype=np.uint8)
    levels[:10, :] = 41
    levels[10:, :] = 44                                  # another band, the same step
    render = radar.radar_render(levels, View(*radar_box_view()))
    assert render.bg_cells == {(0, 0): radar.display_colour(41)} and not render.markers


def test_the_frame_has_twice_the_rows_of_detail():
    levels, _mask = _levels()
    render = radar.radar_render(levels, View(*SAO_PAULO_VIEW))
    assert render.markers                                 # half blocks where the halves differ
    assert render.bg_cells
    for marker in render.markers:
        assert marker.glyph in (radar.HALF_BLOCK_UPPER, radar.HALF_BLOCK_LOWER)
        assert marker.color in radar.PALETTE_HEX


def test_the_radar_cells_select_nothing():
    assert radar.RadarLayer().hit_test_all(3, 3) == []


def test_scattered_clutter_is_dropped_and_a_rain_cell_kept():
    # #12: rings of scattered 10-20 dBZ pixels around the radar are ground clutter.
    levels = np.zeros((100, 100), dtype=np.uint8)
    levels[40:70, 40:70] = 30                              # a rain cell
    rng = np.random.default_rng(12)
    speckle = rng.random((100, 100)) < 0.15                # sparse rain pixels: the rings
    speckle[30:80, 30:80] = False
    levels[speckle] = 5
    kept = radar.drop_clutter(levels)
    assert not kept[speckle].any()
    assert (kept[42:68, 42:68] == 30).all()                # the inside of the cell stays
    assert kept.dtype == levels.dtype


def test_the_stored_frame_loses_its_clutter_and_keeps_most_rain():
    levels, _mask = _levels()
    kept = radar.drop_clutter(levels)
    assert ((kept > 0) <= (levels > 0)).all()
    assert (kept > 0).sum() >= 0.5 * (levels > 0).sum()


# -- gaps found by mutation testing ------------------------------------------------------

def _drop_clutter_pixel_by_pixel(levels):
    """drop_clutter as a plain loop over the pixels, kept as the reference."""
    radius = radar.CLUTTER_WINDOW // 2
    kept = np.zeros_like(levels)
    for y, x in zip(*np.nonzero(levels)):
        window = levels[max(0, y - radius):y + radius + 1, max(0, x - radius):x + radius + 1]
        if (window > 0).sum() >= radar.CLUTTER_SHARE * window.size:
            kept[y, x] = levels[y, x]
    return kept


@pytest.mark.parametrize("shape, wet", [((40, 40), 0.5), ((23, 61), 0.3), ((7, 5), 0.6), ((1, 12), 0.5)])
def test_drop_clutter_matches_the_pixel_by_pixel_rule(shape, wet):
    rng = np.random.default_rng(sum(shape))
    levels = np.where(rng.random(shape) < wet, rng.integers(1, 50, shape), 0).astype(np.uint8)
    assert np.array_equal(radar.drop_clutter(levels), _drop_clutter_pixel_by_pixel(levels))


def _half_cells_point_by_point(levels, view, supersample=radar.SUPERSAMPLE):
    """half_cell_levels as a plain loop over the points of each half cell, kept as the reference."""
    min_lon, min_lat, max_lon, max_lat = radar.BBOX
    height, width = levels.shape
    out = np.zeros((view.height * 2, view.width), dtype=np.int64)
    for row in range(view.height * 2):
        for col in range(view.width):
            wet = []
            for i in range(supersample):
                lat = view.origin_lat - (row * supersample + i + 0.5) / (view.height * 2 * supersample) * view.lat_span
                py = math.floor((max_lat - lat) / (max_lat - min_lat) * height)
                for j in range(supersample):
                    lon = view.origin_lon + (col * supersample + j + 0.5) / (view.width * supersample) * view.lon_span
                    lon = (lon + 180.0) % 360.0 - 180.0
                    px = math.floor((lon - min_lon) / (max_lon - min_lon) * width)
                    if 0 <= py < height and 0 <= px < width and levels[py, px] > 0:
                        wet.append(int(levels[py, px]))
            if len(wet) >= radar.MIN_COVERAGE * supersample * supersample:
                out[row, col] = round(sum(wet) / len(wet))
    return out


def _box_view(west, north, lon_span, lat_span, width, height):
    return SimpleNamespace(origin_lon=west, origin_lat=north, lon_span=lon_span, lat_span=lat_span,
                           width=width, height=height)


@pytest.mark.parametrize("view", [
    _box_view(-47.3, -23.0, 1.2, 1.1, 13, 7),          # the whole box and a margin on every side
    _box_view(-46.9, -23.4, 0.3, 0.2, 9, 5),           # inside the box
    _box_view(-46.45, -23.85, 0.4, 0.3, 8, 4),         # over the south-east corner
])
def test_half_cell_levels_match_the_point_by_point_rule(view):
    rng = np.random.default_rng(29)
    levels = np.where(rng.random((37, 41)) < 0.5, rng.integers(1, 50, (37, 41)), 0).astype(np.uint8)
    assert np.array_equal(radar.half_cell_levels(levels, view), _half_cells_point_by_point(levels, view))


def test_a_view_one_turn_around_the_earth_away_reads_the_same_frame():
    rng = np.random.default_rng(3)
    levels = np.where(rng.random((37, 41)) < 0.5, rng.integers(1, 50, (37, 41)), 0).astype(np.uint8)
    view = _box_view(-47.3, -23.0, 1.2, 1.1, 13, 7)
    shifted = _box_view(-47.3 + 360.0, -23.0, 1.2, 1.1, 13, 7)
    halves = radar.half_cell_levels(levels, view)
    assert halves.any() and np.array_equal(radar.half_cell_levels(levels, shifted), halves)


def test_the_first_and_last_pixel_columns_of_the_frame_are_read():
    # A view on the frame's own box, three points per pixel: each column of cells reads one column of pixels.
    min_lon, min_lat, max_lon, max_lat = radar.BBOX
    view = _box_view(min_lon, max_lat, max_lon - min_lon, max_lat - min_lat, 4, 2)
    levels = np.zeros((4, 4), dtype=np.uint8)
    levels[:, 0], levels[:, 3] = 20, 40
    assert radar.half_cell_levels(levels, view).tolist() == [[20, 0, 0, 40]] * 4


def _pixel(lon, lat, shape=(1000, 1000)):
    min_lon, min_lat, max_lon, max_lat = radar.BBOX
    return (int((max_lat - lat) / (max_lat - min_lat) * shape[0]),
            int((lon - min_lon) / (max_lon - min_lon) * shape[1]))


def test_the_fixed_clutter_west_of_the_city_is_masked_and_the_mask_stays_small():
    # #24: echoes in every frame of two captures five hours apart, the second one dry.
    mask = radar.fixed_clutter()
    assert mask.shape == radar.radar_clutter.SHAPE
    assert 0 < mask.sum() <= 1000, "about 0.1 % of the frame at most: rain there is hidden"
    for lon, lat in [(-46.81, -23.483), (-46.792, -23.497)]:   # Barueri / Santana de Parnaíba
        row, col = _pixel(lon, lat)
        assert mask[row - 3:row + 4, col - 3:col + 4].any()
    row, col = _pixel(-46.63, -23.55)                         # the city centre is not masked
    assert not mask[row - 20:row + 21, col - 20:col + 21].any()


def test_drop_fixed_clutter_clears_only_the_masked_pixels():
    mask = radar.fixed_clutter()
    levels = np.full(mask.shape, 20, dtype=np.uint8)
    kept = radar.drop_fixed_clutter(levels)
    assert kept.dtype == levels.dtype
    assert not kept[mask].any() and (kept[~mask] == 20).all()
    other = np.full((800, 800), 20, dtype=np.uint8)            # an image of another size: unchanged
    assert radar.drop_fixed_clutter(other) is other


def test_the_stored_frame_keeps_nearly_all_its_rain_under_the_fixed_mask():
    levels, _mask = _levels()
    kept = radar.drop_clutter(levels)
    fixed = radar.drop_fixed_clutter(kept)
    assert (fixed > 0).sum() >= 0.99 * (kept > 0).sum()
