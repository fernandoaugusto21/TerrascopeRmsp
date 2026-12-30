"""The package registers its layers, its tab and its weather provider through the core entry points."""

import pytest

from terrascope import testing
from terrascope.core.ui.map import attribution_lines
from terrascope_br_core.net import SourceError
from terrascope_br_core.sources import ibge, inmet
from terrascope_rmsp.sources import cge, chuva_online, mananciais, roads, spaguas, trilhos
from terrascope_rmsp.tabs import grande_sp_tabs

LAYER_NAMES = {"br_viario", "br_radar", "br_pmsp_cge", "sabesp_pressao", "geosampa_piscinoes", "sabesp_mananciais",
               "enel_falta_luz", "osm_energia", "geosampa_onibus", "osm_trilhos"}
CORE_LAYER_NAMES = {"br_global_rain", "br_global_temp", "br_ufs", "br_municipios", "br_inmet_alerts"}


def test_the_entry_points_are_registered():
    testing.check_entry_points("terrascope-rmsp", layers=LAYER_NAMES, tabs=["grande_sp"], weather_providers=["rmsp"])


def test_the_grande_sp_tab_lists_its_layers_and_the_common_ones_and_zooms_to_4096():
    tab = grande_sp_tabs()[0]
    assert tab["name"] == "grande_sp" and tab["label"] == "GRANDE SP"
    assert set(tab["layers"]) - {"basemap"} == LAYER_NAMES | CORE_LAYER_NAMES
    assert tab["zoom_max"] == 4096
    assert tab["place_names"] is False and tab["detailed"] is True
    view = tab["view"]
    assert -24.1 < view["lat"] < -23.1 and -47.2 < view["lon"] < -45.7   # inside the RMSP box


def test_the_core_accepts_the_tab():
    testing.check_tab(grande_sp_tabs()[0])
    assert "attribution" not in grande_sp_tabs()[0]   # the core derives the line from the layers


def test_every_source_has_a_credit():
    for layer in (ibge.StateOutlinesLayer, ibge.MunicipalityOutlinesLayer, inmet.InmetAlertsLayer,
                  chuva_online.RadarLayer, cge.CgeAlertsLayer, roads.RoadsLayer):
        assert layer.credit, layer.__name__


def test_the_tab_line_names_every_source_once():
    line = testing.tab_credit_line("grande_sp")
    sources = line.split(", ")
    assert len(sources) == len(set(sources))
    for credit in ("IBGE", "IAG-USP", "INMET", "CGE", "RainViewer", "Open-Meteo", "OpenStreetMap"):
        assert credit in sources, line
    assert "SP Águas" not in sources


def test_rain_and_temperature_are_drawn_under_the_iag_radar():
    names = testing.layer_order()
    rain, temp, radar = (names.index(n) for n in ("br_global_rain", "br_global_temp", "br_radar"))
    assert rain < radar and temp < radar
    assert names.index("weather") < rain  # the core's own layers stay first


def test_the_cge_layer_is_drawn_over_the_municipality_outlines():
    names = testing.layer_order()
    assert names.index("br_municipios") < names.index("br_pmsp_cge")
    assert {"br_municipios", "sabesp_pressao"} <= set(cge.CgeAlertsLayer.draw_after)
    assert chuva_online.RadarLayer.draw_after == ("br_global_rain", "sabesp_pressao")


def test_sp_aguas_is_inactive_and_asks_nothing(monkeypatch):
    """The SP Águas gauges stay in the code for later use, but are not registered,
    not in the tab, not credited, and fetch nothing."""
    assert spaguas.ENABLED is False
    assert "br_gauges" not in grande_sp_tabs()[0]["layers"]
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
    testing.check_toggle_keys("terrascope-br-core", "terrascope-rmsp")


def test_the_energy_layers_come_after_the_tints_the_grid_over_the_outages():
    names = testing.layer_order()
    outages, grid = names.index("enel_falta_luz"), names.index("osm_energia")
    for tinted in ("br_radar", "br_pmsp_cge", "br_inmet_alerts", "sabesp_pressao"):
        assert names.index(tinted) < outages, tinted
    assert outages < grid


def test_the_transport_layers_come_last_the_buses_after_the_rail():
    names = testing.layer_order()
    grid, buses, rail = (names.index(name) for name in ("osm_energia", "geosampa_onibus", "osm_trilhos"))
    assert grid < rail < buses        # the bus layer reads what the rail drew in the frame (#88)


def test_the_map_credits_openstreetmap_once():
    """The core adds OpenStreetMap's credit to every tab; a layer that names it again doubles it (#89)."""
    rail, water = trilhos.RailLayer(), mananciais.SabespReservoirsLayer()
    for layer in (rail, water):
        layer.enabled = layer.shown = layer.drawn = True
    water._water_layers = [([], "#ffffff")]
    lines = attribution_lines(testing.tab_credit_line("grande_sp"), rail.credits() + water.credits())
    assert sum("OpenStreetMap" in line for line in lines) == 1, lines
