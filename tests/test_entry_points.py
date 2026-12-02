"""The package registers its layers, its tab and its weather provider through the core entry points."""

import importlib.metadata

import pytest

from terrascope.core.registry import build_layers

from terrascope_br_core.net import SourceError
from terrascope_br_core.sources import ibge, inmet
from terrascope_rmsp.sources import cge, chuva_online, roads, spaguas
from terrascope_rmsp.tabs import grande_sp_tabs

LAYER_NAMES = {"br_viario", "br_radar", "br_inundation_cge"}
CORE_LAYER_NAMES = {"br_global_rain", "br_global_temp", "br_ufs", "br_municipios", "br_inmet_alerts"}


def _ours(group, package="terrascope-rmsp"):
    return [
        entry_point for entry_point in importlib.metadata.entry_points(group=group)
        if entry_point.dist is not None and entry_point.dist.metadata["Name"] == package
    ]


def test_layer_entry_points_are_registered():
    assert {entry_point.name for entry_point in _ours("terrascope.layers")} == LAYER_NAMES


def test_tab_entry_point_is_registered():
    assert [entry_point.name for entry_point in _ours("terrascope.tabs")] == ["grande_sp"]


def test_weather_provider_entry_point_is_registered():
    assert [entry_point.name for entry_point in _ours("terrascope.weather_providers")] == ["rmsp"]


def test_the_grande_sp_tab_lists_its_layers_and_the_common_ones_and_zooms_to_4096():
    tab = grande_sp_tabs()[0]
    assert tab["name"] == "grande_sp" and tab["label"] == "GRANDE SP"
    assert set(tab["layers"]) - {"basemap"} == LAYER_NAMES | CORE_LAYER_NAMES
    assert tab["zoom_max"] == 4096
    assert tab["place_names"] is False and tab["detailed"] is True
    view = tab["view"]
    assert -24.1 < view["lat"] < -23.1 and -47.2 < view["lon"] < -45.7   # inside the RMSP box


def test_the_core_accepts_the_tab():
    from terrascope.core import config, plugins

    assert set(grande_sp_tabs()[0]) <= set(plugins.TAB_KEYS)
    assert grande_sp_tabs()[0]["zoom_max"] <= config.TAB_ZOOM_MAX_LIMIT


def test_tab_attribution_credits_every_source():
    attribution = grande_sp_tabs()[0]["attribution"]
    for layer in (ibge.StateOutlinesLayer, ibge.MunicipalityOutlinesLayer, inmet.InmetAlertsLayer,
                  chuva_online.RadarLayer, cge.CgeAlertsLayer, roads.RoadsLayer):
        assert layer.credit in attribution


def test_rain_and_temperature_are_drawn_under_the_iag_radar():
    names = [layer.name for layer in build_layers()]
    rain, temp, radar = (names.index(n) for n in ("br_global_rain", "br_global_temp", "br_radar"))
    assert rain < radar and temp < radar
    assert names.index("weather") < rain  # the core's own layers stay first


def test_sp_aguas_is_inactive_and_asks_nothing(monkeypatch):
    """The SP Águas gauges stay in the code for later use, but are not registered,
    not in the tab, not credited, and fetch nothing."""
    assert spaguas.ENABLED is False
    assert "br_gauges" not in grande_sp_tabs()[0]["layers"]
    assert "SP Águas" not in grande_sp_tabs()[0]["attribution"]
    asked = []
    monkeypatch.setattr(spaguas, "get", lambda *args, **kwargs: asked.append(args))
    layer = spaguas.RainGaugeLayer()
    layer.enabled = layer.shown = True
    assert not layer.is_due() and layer.refresh_if_due(force=False) is False   # no retry loop
    with pytest.raises(SourceError):
        layer.fetch()
    assert asked == []


def test_every_layer_key_is_accepted_by_the_core():
    """The core skips a plugin layer whose key the app reserves or another layer uses
    (TerrascopeBrCore's layers included)."""
    from terrascope.core import plugins

    reserved = plugins.reserved_toggle_keys()
    taken: dict[str, str] = {}
    for entry_point in [*_ours("terrascope.layers", "terrascope-br-core"), *_ours("terrascope.layers")]:
        layer = entry_point.load()
        problem = plugins.toggle_key_problem(layer.toggle_key, taken, reserved)
        assert problem is None, f"{entry_point.name}: {problem}"
        if layer.toggle_key:
            taken[layer.toggle_key.lower()] = entry_point.name
