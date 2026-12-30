"""Sabesp's supply systems (#45): reading the reservoir portal's API from recorded answers, the
cache rules (the register once a week, the last copy kept), the marks, the info box, the legend
and the place in the draw order beside the other sanitation layers."""

from __future__ import annotations

import json
import pathlib

import pytest

from terrascope import testing
from terrascope.api import View

from terrascope_rmsp import store
from terrascope_rmsp.sources import mananciais
from terrascope_br_core.net import SourceError

DATA = pathlib.Path(__file__).parent / "data"
SYSTEMS = (DATA / "mananciais_sistemas.json").read_bytes()
STATIONS = (DATA / "mananciais_postos.json").read_bytes()
SUMMARY = (DATA / "mananciais_resumo_28122026.json").read_bytes()
LATEST = (DATA / "mananciais_ultima_data.json").read_bytes()
RMSP = View(-46.63, -23.55, 96, 160, 50)


@pytest.fixture
def layer(monkeypatch):
    def no_release(_name):
        raise SourceError("no release in these tests")

    # The outlines of the reservoirs have their own tests (test_water); no test asks GitHub.
    monkeypatch.setattr(mananciais.roads, "_latest_asset", no_release)
    made = mananciais.SabespReservoirsLayer()
    made.enabled = True
    made.shown = True
    yield made
    store.path("sabesp", "mananciais.json").unlink(missing_ok=True)
    store.path("sabesp", "mananciais_sistemas.json").unlink(missing_ok=True)


def _answers(**changes):
    answers = {
        mananciais.SYSTEMS_URL: (200, SYSTEMS, {}),
        mananciais.STATIONS_URL: (200, STATIONS, {}),
        mananciais.LATEST_URL: (200, LATEST, {}),
        mananciais.SUMMARY_URL.format(day="2026-12-28"): (200, SUMMARY, {}),
    }
    answers.update(changes)
    return answers


def _fetch(layer, monkeypatch, answers=None, asked=None):
    answers = answers or _answers()

    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        if asked is not None:
            asked.append(url)
        answer = answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(mananciais, "get", fake_get)
    layer.fetch()
    layer.reload()


# ---- reading ----------------------------------------------------------------------------

def test_the_register_places_each_system_at_its_dam():
    register = {system["name"]: system for system in mananciais.parse_register(SYSTEMS, STATIONS)}
    assert set(register) == {"Cantareira", "Alto Tietê", "Guarapiranga", "Cotia", "Rio Grande", "Rio Claro",
                             "São Lourenço"}, "the aggregate and the old Cantareira are left out"
    cantareira = register["Cantareira"]
    assert cantareira["dam"] == "Barragem Paiva Castro"          # inside the RMSP, not the Jaguari
    assert (round(cantareira["lat"], 3), round(cantareira["lon"], 3)) == (-23.329, -46.678)
    assert register["Alto Tietê"]["dam"] == "Barragem Taiaçupeba"
    assert register["São Lourenço"]["dam"] == "Reservatório UHE França"   # no "Barragem": its first station


def test_the_summary_gives_the_figures_of_each_system():
    figures = mananciais.parse_summary(SUMMARY)
    cantareira = figures[64]
    assert cantareira["volume"] == pytest.approx(76.42485) and cantareira["change"] == pytest.approx(0.16917)
    assert cantareira["rain"] == pytest.approx(8.3) and cantareira["rain_month"] == pytest.approx(284.975)
    assert figures[67]["volume"] > 100                             # Cotia over its useful volume
    assert figures[75]["rain"] is None                             # the aggregate has no rain


def test_the_latest_day_is_read_and_a_bad_answer_refused():
    assert mananciais.parse_latest(LATEST) == "2026-12-28"
    for body in (b'{"data": 5}', b'{"no": "data"}', b"not json"):
        with pytest.raises(ValueError):
            mananciais.parse_latest(body)


def test_the_volume_bands():
    assert [mananciais.band_color(v) for v in (5, 20, 48.2, 76.4, 102.3)] == [
        "#ff3b30", "#ff9500", "#ffd60a", "#4ea1ff", "#4ea1ff"]
    assert mananciais.band_color(None) == mananciais.NO_DATA_COLOR


# ---- cache --------------------------------------------------------------------------------

def test_a_fetch_keeps_the_systems_of_the_register_found_in_the_summary(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    names = sorted(system["name"] for system in layer.items)
    assert names == ["Alto Tietê", "Cantareira", "Cotia", "Guarapiranga", "Rio Claro", "Rio Grande",
                     "São Lourenço"], "id 71 is not in the register"
    assert layer.day == "2026-12-28" and layer.data_time is not None and not layer.has_problem()


def test_the_register_is_asked_once_a_week(layer, monkeypatch):
    asked: list = []
    _fetch(layer, monkeypatch, asked=asked)
    assert mananciais.SYSTEMS_URL in asked and mananciais.STATIONS_URL in asked
    asked.clear()
    _fetch(layer, monkeypatch, asked=asked)
    assert asked == [mananciais.LATEST_URL, mananciais.SUMMARY_URL.format(day="2026-12-28")]


def test_a_failing_site_keeps_the_last_copy(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    before = [system["volume"] for system in layer.items]
    with pytest.raises(SourceError):
        _fetch(layer, monkeypatch, _answers(**{mananciais.LATEST_URL: SourceError("HTTP 503")}))
    layer.reload()
    assert [system["volume"] for system in layer.items] == before


def test_without_a_register_the_fetch_fails(layer, monkeypatch):
    with pytest.raises(SourceError):
        _fetch(layer, monkeypatch, _answers(**{mananciais.SYSTEMS_URL: SourceError("HTTP 500")}))


def test_a_summary_without_the_systems_is_an_error(layer, monkeypatch):
    empty = (200, json.dumps({"data": []}).encode(), {})
    with pytest.raises(SourceError):
        _fetch(layer, monkeypatch, _answers(**{mananciais.SUMMARY_URL.format(day="2026-12-28"): empty}))


def test_nothing_is_asked_while_the_layer_is_off(layer):
    layer.shown = False
    assert not layer.is_due()


# ---- drawing, info box, legend ----------------------------------------------------------------

def test_each_system_is_a_mark_and_its_name_with_the_volume(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    render = layer.render(RMSP)
    labels = [marker.label for marker in render.markers if marker.label]
    assert "Cantareira 76%" in labels and "Cotia 102%" in labels
    marks = [marker for marker in render.markers if marker.glyph == mananciais.MARK]
    rio_claro = next(marker for marker in marks if marker.item["name"] == "Rio Claro")
    assert rio_claro.color == "#ffd60a"                           # 48.2%
    with testing.in_language("pt_BR"):
        assert layer.label(rio_claro.item) == "Rio Claro 48%"


def test_the_change_of_the_day_has_an_arrow_and_a_colour(layer, monkeypatch):
    assert mananciais.change_mark(0.16917) == ("↑0.2", "#34c759")
    assert mananciais.change_mark(-0.06) == ("↓0.1", "#ff453a")
    # Nothing at the precision shown: neither up nor down, and no "-0.0".
    assert mananciais.change_mark(0.04) == mananciais.change_mark(-0.04) == ("—0.0", mananciais.NO_DATA_COLOR)
    assert mananciais.change_mark(None) is None
    _fetch(layer, monkeypatch)
    markers = layer.render(RMSP).markers
    name = next(marker for marker in markers if marker.label == "Cantareira 76%")
    change = next(marker for marker in markers if marker.item is name.item and marker.label == "↑0.2")
    # One cell after the volume: the core draws the two together or not at all.
    assert (change.x, change.y, change.color) == (name.x + len(name.label) + 1, name.y, "#34c759")
    assert [item["name"] for _distance, item in layer.hit_test_all(change.x + 2, change.y)] == ["Cantareira"]
    for system in layer.items:
        system["change"] = None
    assert not [marker for marker in layer.render(RMSP).markers if marker.label and marker.label[0] in "↑↓—"]
    with testing.in_language("pt_BR"):
        assert mananciais.change_mark(0.16917)[0] == "↑0,2"


def test_a_click_on_the_name_selects_the_system_and_the_box_shows_the_day(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    render = layer.render(RMSP)
    name = next(marker for marker in render.markers if marker.label == "Guarapiranga 82%")
    hits = layer.hit_test_all(name.x + 3, name.y)
    assert [item["name"] for _distance, item in hits] == ["Guarapiranga"]
    layer.selected = hits[0][1]
    rows = dict(layer.info_rows())
    assert rows["SYSTEM"] == "Guarapiranga" and rows["DAM"] == "Barragem Guarapiranga"
    assert rows["VOLUME"] == "81.9% · 140.2\u00a0hm³"
    assert rows["CHANGE"] == "↓ -0.06 points in the day"
    assert rows["RAIN MONTH"] == "180\u00a0mm (mean 172 mm)"
    assert rows["DATA OF"] == "28/12/2026" and rows["SOURCE"] == "Sabesp"
    with testing.in_language("pt_BR"):
        rows = dict(layer.info_rows())
        assert rows["VOLUME"] == "81,9% · 140,2\u00a0hm³" and rows["CHUVA NO MÊS"] == "180\u00a0mm (média 172 mm)"


def test_the_legend_has_the_switch_and_the_volume_bands(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    title, bands = layer.legend_lines()
    assert title.text == "Sanitation · reservoirs (Sabesp)" and title.action == "sabesp_mananciais.toggle"
    assert [item[2] for item in bands.legend_items] == ["below 20%", "20–40%", "40–60%", "60% or more"]
    layer.toggle_shown()
    assert len(layer.legend_lines()) == 1


def test_sabesp_is_credited_while_drawn(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    assert layer.credits() == []
    layer.render(RMSP)
    assert layer.credits() == ["Reservoirs: Sabesp (mananciais.sabesp.com.br)"]


def test_the_sanitation_layers_come_together_in_the_draw_order():
    names = testing.layer_order()
    reservoirs, systems, sectors = (names.index(n) for n in ("geosampa_piscinoes", "sabesp_mananciais",
                                                             "sabesp_pressao"))
    assert reservoirs + 1 == systems and systems + 1 == sectors
    assert sectors < names.index("br_inmet_alerts") < names.index("br_pmsp_cge")
    assert sectors < names.index("br_radar")
