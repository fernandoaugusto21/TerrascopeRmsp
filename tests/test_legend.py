"""The legend of each layer stays within two lines, and says something only when the data is not fine."""

import time

import pytest

from terrascope import testing
from terrascope_rmsp.sources import chuva_online, spaguas


@pytest.mark.parametrize("layer_class", [spaguas.RainGaugeLayer, chuva_online.RadarLayer],
                         ids=lambda layer: layer.name)
def test_the_legend_follows_the_source_layer_rules(layer_class):
    layer = layer_class()
    testing.check_source_legend(layer, title=layer.source_name)


def test_stale_radar_says_when_it_was_last_updated():
    layer = chuva_online.RadarLayer()
    layer.data_time = time.time() - 2 * 3600
    layer.error = ""
    assert layer.legend_lines()[1].text.startswith("no update since")
