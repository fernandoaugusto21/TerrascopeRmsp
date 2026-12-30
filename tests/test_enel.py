"""Enel SP's customers without power (#46), with made-up answers (Enel's terms of use forbid copying
the site's content, so no recorded answer is kept): the summary, the outages of the capital by
district, the page limit, the outlines, the tint and the counts, a click and the info box, the
legend and the credits."""

from __future__ import annotations

import json
import types
import urllib.parse

import pytest

from terrascope import testing
from terrascope.api import CFG, LayerRender, Marker, View

from terrascope_rmsp import store
from terrascope_rmsp.sources import enel
from terrascope_rmsp.sources.cge import CITY_POINT
from terrascope_br_core import base, drawn
from terrascope_br_core.net import SourceError
from terrascope_br_core.sources import inmet

CAPITAL_BOX = (-46.8, -23.8, -46.4, -23.4)       # west, south, east, north
OSASCO_BOX = (-47.0, -23.6, -46.85, -23.45)


def _square(west, south, east, north):
    return [[[west, south], [east, south], [east, north], [west, north], [west, south]]]


def _mesh():
    features = [{"properties": {"codarea": code}, "geometry": {"type": "Polygon", "coordinates": _square(*box)}}
                for code, box in (("3550308", CAPITAL_BOX), ("3534401", OSASCO_BOX),
                                  ("3518800", (-46.6, -23.4, -46.3, -23.2)))]   # Guarulhos: EDP, left out
    return json.dumps({"features": features}).encode()


def _districts():
    west, south, east, north = CAPITAL_BOX
    middle = (west + east) / 2
    features = [
        {"properties": {"cd_distrito_municipal": "77", "nm_distrito_municipal": "SANTO AMARO"},
         "geometry": {"type": "Polygon", "coordinates": _square(west, south, middle, north)}},
        {"properties": {"cd_distrito_municipal": "11", "nm_distrito_municipal": "FREGUESIA DO O"},
         "geometry": {"type": "Polygon", "coordinates": _square(middle, south, east, north)}},
    ]
    return json.dumps({"features": features}).encode()


def _households(santo_amaro=30000, freguesia=10000):
    # As IBGE's table 9922 answers: 40,000 households, scaled to the capital's 6,000,000 customers (x150).
    series = [{"localidade": {"id": "355030877", "nome": "Santo Amaro - São Paulo - SP"},
               "serie": {"2022": str(santo_amaro)}},
              {"localidade": {"id": "355030811", "nome": "Freguesia do Ó - São Paulo - SP"},
               "serie": {"2022": str(freguesia)}}]
    return json.dumps([{"id": "381", "resultados": [{"series": series}]}]).encode()


def _summary(capital_items=3, capital_without=1500, stage="0"):
    rows = [
        {"municipio": "São Paulo", "totalItems": capital_items, "clientesTotais": 6000000,
         "clientesSemLuz": capital_without, "qtdEquipeEmAtividade": 150, "qtdEquipeTotal": 160},
        {"municipio": "Osasco", "totalItems": 4, "clientesTotais": 350000, "clientesSemLuz": 120,
         "qtdEquipeEmAtividade": 5, "qtdEquipeTotal": 9},
        {"municipio": "Embu", "totalItems": 0, "clientesTotais": 120000, "clientesSemLuz": 0,
         "qtdEquipeEmAtividade": 0, "qtdEquipeTotal": 2},
        {"municipio": "Vargem Grande", "totalItems": 1, "clientesTotais": 27000, "clientesSemLuz": 2,
         "qtdEquipeEmAtividade": 1, "qtdEquipeTotal": 1},
        {"municipio": "Somewhere Else", "totalItems": 9, "clientesTotais": 10, "clientesSemLuz": 9},
    ]
    meta = {"lastUpdate": "29/12/2026 09:13:39", "totalMunicipios": 24, "totalEquipes": 172,
            "estagioOperacao": stage}
    return json.dumps({"meta": meta, "data": rows}).encode()


def _outage(bairro, affected, status="Em preparação", kind="Não Programado", forecast="29/12/2026 11:32:23"):
    return {"municipio": "São Paulo", "bairro": bairro, "totalAfetados": affected, "totalClientes": 6000000,
            "status": status, "tipo": kind, "previsao": forecast, "causa": "X", "numeroOcorrencia": "1-1"}


def _page(outages, page, pages):
    meta = {"page": page, "pageSize": 100, "totalPages": pages, "hasNext": page < pages}
    return json.dumps({"meta": meta, "data": outages}).encode()


PAGES = [[_outage("Santo Amaro", 1000), _outage("Santo Amaro", 300, "Em execução", forecast="29/12/2026 14:00:00"),
          _outage("Freguesia do Ó", 150, "Em deslocamento", "Programado"), _outage("Lugar Nenhum", 50)]]


@pytest.fixture
def layer(monkeypatch):
    # The made-up outages were updated at 09:13:39 on 29/12/2026: the legend reads them a minute later,
    # not stale as it would be on the clock of the day the tests run.
    monkeypatch.setattr(base, "time", types.SimpleNamespace(time=lambda: enel.enel_time("29/12/2026 09:14:39")))
    made = enel.EnelOutagesLayer()
    made.enabled = True
    made.shown = True
    yield made
    for name in ("ocorrencias", "municipios", "distritos", "domicilios"):
        store.path("enel", f"{name}.json").unlink(missing_ok=True)


def _serve(monkeypatch, summary=None, pages=PAGES, mesh=None, districts=None, asked=None, households=None):
    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        if asked is not None:
            asked.append(url)
        if url == enel.SUMMARY_URL:
            answer = summary if summary is not None else _summary()
        elif url == enel.MESH_URL:
            answer = mesh if mesh is not None else _mesh()
        elif url == enel.DISTRICTS_URL:
            answer = districts if districts is not None else _districts()
        elif url == enel.HOUSEHOLDS_URL:
            answer = households if households is not None else _households()
        else:
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            assert query["municipio"] == ["São Paulo"] and query["sortBy"] == ["totalAfetados"]
            page = int(query["page"][0])
            answer = _page(pages[page - 1] if page <= len(pages) else [], page, len(pages))
        if isinstance(answer, Exception):
            raise answer
        return 200, answer, {}

    monkeypatch.setattr(enel, "get", fake_get)


def _load(layer, monkeypatch, **kwargs):
    _serve(monkeypatch, **kwargs)
    layer.fetch()
    layer.reload()


def _item(layer, item_id):
    return next(item for item in layer.items if item["id"] == item_id)


def test_names_match_the_ibge_codes_and_times_are_read_as_sao_paulo_time():
    assert enel.municipality_code("Embu") == "3515004"
    assert enel.municipality_code("Vargem Grande") == "3556453"
    assert enel.municipality_code("Santana De Parnaiba") == "3547304"
    assert enel.municipality_code("Embu-Guaçu") == "3515103"
    assert enel.municipality_code("Guarulhos") is None          # EDP SP's
    assert len(enel.ENEL_CODES) == 24 and enel.OTHER_CITIES == 15
    assert enel.enel_time("29/12/2026 09:13:39") == 1798546419.0   # 12:13:39 UTC
    assert enel.enel_time("soon") is None


def test_the_summary_keeps_the_known_municipalities():
    summary = enel.parse_summary(_summary())
    assert [city["code"] for city in summary["municipalities"]] == ["3550308", "3534401", "3515004", "3556453"]
    osasco = summary["municipalities"][1]
    assert (osasco["total"], osasco["without"], osasco["items"], osasco["teams_active"], osasco["teams"]) == (
        350000, 120, 4, 5, 9)
    assert (summary["stage"], summary["teams"]) == ("0", 172)
    for bad in (b"[]", b"not json", b'{"data": [{"municipio": "Nowhere"}]}'):
        with pytest.raises(ValueError):
            enel.parse_summary(bad)


def test_the_capital_is_tinted_by_district_and_the_others_as_a_whole(layer, monkeypatch):
    _load(layer, monkeypatch)
    ids = sorted(item["id"] for item in layer.items)
    # Embu and Vargem Grande have no outline in the made-up mesh; Guarulhos is not Enel's.
    assert ids == ["city-3534401", "district-11", "district-77"]
    santo_amaro, freguesia = _item(layer, "district-77"), _item(layer, "district-11")
    assert (santo_amaro["name"], santo_amaro["without"], santo_amaro["items"]) == ("Santo Amaro", 1300, 2)
    assert santo_amaro["color"] == enel.SCALE[1][1]              # 1,000 to 9,999
    assert (freguesia["without"], freguesia["planned"], freguesia["color"]) == (150, 1, enel.SCALE[0][1])
    assert freguesia["name"] == "Freguesia do Ó"            # Enel's spelling, with the accent
    assert _item(layer, "city-3534401")["color"] == enel.SCALE[0][1]
    assert enel.colour_of(75) is None and enel.colour_of(76) == enel.SCALE[0][1] and enel.colour_of(10000) == enel.SCALE[2][1]
    assert layer.capital["unmatched"] == 50                    # "Lugar Nenhum" is no district
    assert layer.data_time == enel.enel_time("29/12/2026 09:13:39")


def test_without_the_districts_the_capital_is_one_area(layer, monkeypatch):
    _serve(monkeypatch, districts=SourceError("HTTP 503"))
    with pytest.raises(SourceError, match="GeoSampa"):
        layer.fetch()
    layer.reload()
    assert "city-3550308" in [item["id"] for item in layer.items]


def test_the_capital_is_read_up_to_max_pages_biggest_first(layer, monkeypatch):
    asked = []
    pages = [[_outage("Santo Amaro", 10)] for _ in range(enel.MAX_PAGES + 2)]
    _load(layer, monkeypatch, pages=pages, summary=_summary(capital_items=len(pages)), asked=asked)
    page_calls = [url for url in asked if "municipio=" in url]
    assert len(page_calls) == enel.MAX_PAGES
    assert "municipio=S%C3%A3o+Paulo" in page_calls[0]
    texts = [line.text for line in layer.legend_lines()]
    assert f"capital: the {enel.MAX_PAGES} biggest of {len(pages)} outages" in texts


def test_no_outage_page_is_asked_when_the_capital_has_none(layer, monkeypatch):
    asked = []
    _load(layer, monkeypatch, summary=_summary(capital_items=0, capital_without=0), asked=asked)
    assert not [url for url in asked if "municipio=" in url]
    assert all(item["without"] == 0 for item in layer.items if item["kind"] == "district")


def test_the_households_of_the_districts():
    assert enel.parse_households(json.loads(_households())) == {"santo amaro": 30000, "freguesia do o": 10000}
    for bad in ([], [{"resultados": []}], [{"resultados": [{"series": [{"serie": {"2022": "-"}}]}]}]):
        with pytest.raises(ValueError):
            enel.parse_households(bad)


def test_braille_outlines_in_the_class_colours_over_a_tint(layer, monkeypatch):
    _load(layer, monkeypatch)
    wide = layer.render(View(-46.7, -23.6, 96, 160, 50))
    assert not wide.lines
    # Tints only (#77): a cell in the full colour hides the names (#64).
    assert set(wide.bg_cells.values()) == {_tint(0), _tint(1)}
    # Freguesia do Ó (150) and Osasco (120) in the first class, Santo Amaro (1,300) in the second, on top;
    # no grey district edges below their zoom.
    assert [colour for _lines, colour in wide.line_layers] == [enel.SCALE[0][1], enel.SCALE[1][1]]
    assert all(any(char != "\u2800" and char != " " for char in "".join(lines)) for lines, _ in wide.line_layers)
    assert [marker.label for marker in wide.markers] == []     # no label below CITY_LABEL_ZOOM
    city = layer.render(View(-46.7, -23.6, 192, 160, 50))
    assert [colour for _lines, colour in city.line_layers] == [enel.OUTLINE_COLOR, enel.SCALE[0][1],
                                                               enel.SCALE[1][1]]
    assert "Osasco [120][0.03%]" in [marker.label for marker in city.markers]   # its name is not on the map
    close = layer.render(View(-46.6, -23.6, 512, 160, 50))
    labels = [marker.label for marker in close.markers]
    assert "Santo Amaro [1,300][≈0.03%]" in labels and "Freguesia do Ó [150][≈0.01%]" in labels


@pytest.mark.parametrize("count, shown", ((75, False), (76, True)))
def test_only_areas_with_more_than_75_are_outlined_and_labelled(layer, monkeypatch, count, shown):
    _load(layer, monkeypatch, pages=[[_outage("Santo Amaro", 2000), _outage("Freguesia do Ó", count)]],
          summary=_summary(capital_items=2))
    close = layer.render(View(-46.6, -23.6, 512, 160, 50))
    labels = [marker.label for marker in close.markers]
    assert any(label.startswith("Santo Amaro [2,000]") for label in labels)
    assert any(label.startswith("Freguesia do Ó") for label in labels) is shown
    assert (_item(layer, "district-11")["color"] is not None) is shown


CLOSE = View(-46.6, -23.6, 512, 160, 50)
WIDE = View(-46.7, -23.6, 192, 160, 50)


def _tint(level):
    return inmet.tint(enel.SCALE[level][1], CFG["map"]["land_color"], enel.FILL_STRENGTH)


class _Under:
    enabled = shown = True


def _under(name, view, cells=None, markers=()):
    """A layer under Enel's that drew this in the view."""
    under = _Under()
    under.name = name
    drawn.note(under, view, LayerRender(None, "#000000", markers=list(markers), bg_cells=cells))
    return under   # kept by the test: a layer that is gone is not read


def _city_name(name, x, y):
    return Marker(x, y, "#ffffff", label=f"• {name}", item={"name": name})


def _everywhere(view, colour):
    return {(x, y): colour for x in range(view.width) for y in range(view.height)}


def test_the_fill_goes_over_a_warning_and_under_the_rain_and_the_cge_states(layer, monkeypatch):
    _load(layer, monkeypatch, pages=[[_outage("Santo Amaro", 1300), _outage("Freguesia do Ó", 40)]],
          summary=_summary(capital_items=2))
    assert "enel_falta_luz" == layer.name and "br_inmet_alerts" in layer.draw_after
    inside, neighbour = (60, 25), (100, 25)                    # Santo Amaro, Freguesia do Ó
    warning = _under("br_inmet_alerts", CLOSE, _everywhere(CLOSE, "#ffff00"))
    cells = layer.render(CLOSE).bg_cells
    assert cells[inside] == _tint(1)
    assert neighbour not in cells                              # 75 or fewer: the warning stays
    state = _under("br_pmsp_cge", CLOSE, {inside: "#f9c74f"})
    assert inside not in layer.render(CLOSE).bg_cells
    state.shown = False
    rain = _under("br_global_rain", CLOSE, {inside: "#0000ff"})
    assert layer.render(CLOSE).bg_cells[inside] == _tint(1)    # the warning hid that rain already
    warning.shown = False
    assert inside not in layer.render(CLOSE).bg_cells
    assert rain.shown


def test_the_cells_under_an_outline_are_tinted(layer, monkeypatch):
    # A warning's edge in the full colour beside the area would hide the line (#77).
    _load(layer, monkeypatch)
    render = layer.render(WIDE)
    lines = [lines for lines, colour in render.line_layers if colour == enel.SCALE[1][1]][0]
    crossed = {(x, y) for y, line in enumerate(lines) for x, char in enumerate(line) if char not in "\u2800 "}
    assert crossed and all(render.bg_cells[cell] == _tint(1) for cell in crossed)


def test_far_out_nothing_is_filled(layer, monkeypatch):
    _load(layer, monkeypatch)
    assert not layer.render(View(-46.7, -23.6, 4, 160, 50)).bg_cells


def test_a_label_is_read_over_the_edge_of_a_warning(layer, monkeypatch):
    _load(layer, monkeypatch)
    _item(layer, "city-3534401")["lat"] = -23.35               # its label off the area
    free = layer.render(WIDE)
    label = next(marker for marker in free.markers if marker.label.startswith("Osasco"))
    first, second = (label.x, label.y), (label.x + 1, label.y)
    assert first not in free.bg_cells
    warning = _under("br_inmet_alerts", WIDE, {first: "#ffff00", second: "#525210"})
    cells = layer.render(WIDE).bg_cells
    # Only the edge, not the warning's own tint.
    assert cells[first] == inmet.tint("#ffff00", CFG["map"]["land_color"]) and second not in cells
    assert warning.shown


def test_the_count_of_a_municipality_goes_under_its_name(layer, monkeypatch):
    _load(layer, monkeypatch)
    names = _under("br_global_temp", WIDE, markers=[_city_name("Osasco", 40, 20)])
    [count] = [marker for marker in layer.render(WIDE).markers if marker.item["kind"] == "city"]
    assert (count.label, count.x, count.y) == ("[120][0.03%]", 42, 21)
    # The selected city has the weather icon, over its label's first character, as a second marker.
    icon = Marker(40, 20, "#ffffff", label="*", item=None)
    names = _under("br_global_temp", WIDE, markers=[_city_name("Osasco", 40, 20), icon])
    assert (40 + enel.NAME_OFFSET, 21) in [(marker.x, marker.y) for marker in layer.render(WIDE).markers]
    names.shown = False                                        # the temperatures switched off
    assert "Osasco [120][0.03%]" in [marker.label for marker in layer.render(WIDE).markers]


@pytest.mark.parametrize("row, others, expected", (
    (20, [(44, 21)], (42, 19)),                                # another name on the row below
    (49, [], (42, 48)),                                        # the last row of the map
    (20, [(44, 21), (44, 19)], None),                          # no room at all
))
def test_a_count_without_room_under_the_name(layer, monkeypatch, row, others, expected):
    _load(layer, monkeypatch)
    names = [_city_name("Osasco", 40, row), *(_city_name(f"Other {x} {y}", x, y) for x, y in others)]
    under = _under("br_global_temp", WIDE, markers=names)
    counts = [(marker.x, marker.y) for marker in layer.render(WIDE).markers if marker.item["kind"] == "city"]
    assert counts == ([expected] if expected else [])
    layer.selected = _item(layer, "city-3534401")              # the selected one always shows
    assert len([marker for marker in layer.render(WIDE).markers if marker.item["kind"] == "city"]) == 1
    assert under.shown


def test_a_selected_district_of_75_or_fewer_shows_its_label(layer, monkeypatch):
    _load(layer, monkeypatch, pages=[[_outage("Santo Amaro", 200), _outage("Freguesia do Ó", 40)]],
          summary=_summary(capital_items=2))
    layer.selected = _item(layer, "district-11")
    close = layer.render(View(-46.6, -23.6, 512, 160, 50))
    # 40 of an estimated 1,500,000 rounds to 0.00%: shown as under 0.01%.
    assert "Freguesia do Ó [40][<0.01%]" in [marker.label for marker in close.markers]
    assert [colour for _lines, colour in close.line_layers] == [enel.OUTLINE_COLOR, enel.SCALE[0][1]]


@pytest.mark.parametrize("above", (-2, -1, 0, 1))
def test_a_label_the_city_name_would_cover_takes_a_clear_row(layer, monkeypatch, above):
    _load(layer, monkeypatch)
    view = View(-46.6, -23.6, 512, 160, 50)
    x, y = view.to_cell(*CITY_POINT)
    item = _item(layer, "district-77")
    item["lon"] = view.origin_lon + (x + 0.5) * view.lon_span / view.width
    item["lat"] = view.origin_lat - (y + above + 0.5) * view.lat_span / view.height
    [marker] = [marker for marker in layer._labels(view, [item])]
    assert marker.label.startswith("Santo Amaro") and marker.y in (y - 1, y + 2)


def test_without_the_households_the_districts_show_no_share(layer, monkeypatch):
    _load(layer, monkeypatch, households=SourceError("HTTP 500"))   # not an error of the layer
    close = layer.render(View(-46.6, -23.6, 512, 160, 50))
    assert "Santo Amaro [1,300]" in [marker.label for marker in close.markers]
    layer.selected = _item(layer, "district-77")
    rows = dict(layer.info_rows())
    assert rows["WITHOUT POWER"] == "1,300" and "CUSTOMERS" not in rows
    assert "Households: IBGE, Censo 2022" not in layer.credits()


def test_a_click_inside_a_district_and_the_info_boxes(layer, monkeypatch):
    _load(layer, monkeypatch)
    layer.render(View(-46.7, -23.6, 512, 120, 40))
    layer.last_markers = []                                    # only the inside of the ring answers
    assert [hit[1]["id"] for hit in layer.hit_test_all(60, 20)] == ["district-77"]
    layer.selected = _item(layer, "district-77")
    rows = dict(layer.info_rows())
    assert rows["DISTRICT"] == "Santo Amaro" and rows["OUTAGES"] == "2"
    assert rows["WITHOUT POWER"] == "1,300 of ≈4,500,000 (≈0.03%)"
    assert rows["CUSTOMERS"] == ("estimated: 30,000 households (IBGE, Censo 2022), scaled to Enel's total "
                                 "for the capital")
    assert rows["STATUS"] == "1 preparing · 1 in progress"
    assert rows["FORECAST"] == "29/12 14:00" and rows["UPDATED"] == "29/12 09:13"
    assert (rows["STAGE"], rows["SOURCE"]) == ("0", "Enel SP")
    layer.selected = _item(layer, "city-3534401")
    rows = dict(layer.info_rows())
    assert rows["CITY"] == "Osasco" and rows["WITHOUT POWER"] == "120 of 350,000 (0.03%)"
    assert rows["CREWS"] == "5 at work of 9"
    with testing.in_language("pt_BR"):
        rows = dict(layer.info_rows())
        assert rows["SEM LUZ"] == "120 de 350.000 (0,03%)" and rows["EQUIPES"] == "5 em atividade de 9"


def test_the_legend_and_the_credits(layer, monkeypatch):
    _load(layer, monkeypatch)
    lines = layer.legend_lines()
    assert lines[0].text == "Energy · customers without power (Enel SP)"
    assert lines[0].action == "enel_falta_luz.toggle"
    assert [item[2] for item in lines[1].legend_items] == ["76–999", "1,000–9,999", "10,000+"]
    texts = [line.text for line in lines]
    assert "not shown: 75 or fewer, or no open data (EDP SP, Elektro: 15 cities)" in texts
    assert "capital: 50 without power in no district" in texts
    assert layer.credits() == []
    layer.render(View(-46.7, -23.6, 96, 160, 50))
    assert layer.credits() == ["Outages: Enel SP", "GeoSampa (CC BY-SA 4.0), City of São Paulo",
                               "Households: IBGE, Censo 2022"]


def test_nothing_is_asked_while_the_layer_is_off(layer):
    layer.shown = False
    assert not layer.is_due()


def test_a_failing_enel_keeps_the_last_copy(layer, monkeypatch):
    _load(layer, monkeypatch)
    _serve(monkeypatch, summary=SourceError("HTTP 503"))
    with pytest.raises(SourceError):
        layer.fetch()
    layer.reload()
    assert len(layer.items) == 3


def test_outlines_that_cannot_be_read_are_an_error_but_the_data_is_kept(layer, monkeypatch):
    _serve(monkeypatch, mesh=SourceError("HTTP 500"))
    with pytest.raises(SourceError, match="IBGE"):
        layer.fetch()
    layer.reload()
    assert [item["kind"] for item in layer.items] == ["district", "district"]   # the capital still draws


def test_outlines_are_not_asked_again_while_fresh(layer, monkeypatch):
    _load(layer, monkeypatch)
    asked = []
    _serve(monkeypatch, asked=asked)
    layer.fetch()
    assert enel.MESH_URL not in asked and enel.DISTRICTS_URL not in asked and enel.HOUSEHOLDS_URL not in asked


def test_a_district_without_an_outage_keeps_geosampa_s_name(layer, monkeypatch):
    _load(layer, monkeypatch, pages=[[_outage("Santo Amaro", 200)]], summary=_summary(capital_items=1))
    assert _item(layer, "district-11")["name"] == "Freguesia do O"


def test_an_area_whose_point_is_out_of_view_is_labelled_on_its_part_in_view(layer, monkeypatch):
    _load(layer, monkeypatch)
    # The view ends north of the middle of Santo Amaro (-46.7, -23.6): only its north is on the map.
    view = View(-46.7, -23.45, 700, 160, 50)
    district = _item(layer, "district-77")
    assert view.to_cell(district["lon"], district["lat"]) is None
    [label] = [marker for marker in layer.render(view).markers if marker.item is district]
    assert label.label == "Santo Amaro [1,300][≈0.03%]"
    rows = layer._cells_in_view(view, district)
    assert {label.x - 1 + dx for dx in range(len(label.label) + 2)} <= set(rows[label.y])
    # A name on that place moves it, still inside.
    names = _under("br_pmsp_cge", view, markers=[Marker(label.x, label.y, "#ffffff", label="Santo Amaro")])
    [moved] = [marker for marker in layer.render(view).markers if marker.item is district]
    assert moved.y != label.y and set(range(moved.x, moved.x + len(moved.label))) <= set(rows[moved.y])
    assert names.shown


def test_a_part_too_narrow_for_the_label_gets_none():
    rows = {4: list(range(10)), 5: list(range(4)) + list(range(6, 14))}
    assert enel._places_inside(rows, 8, set()) == [(1, 4)]
    assert enel._places_inside(rows, 9, set()) == []           # a blank cell at each end
    assert enel._places_inside(rows, 6, {(3, 4)}) == [(7, 5)]
    assert enel._places_inside({}, 3, set()) == []


def test_a_district_moves_off_the_name_of_a_subprefeitura(layer, monkeypatch):
    _load(layer, monkeypatch)
    [before] = [marker for marker in layer.render(CLOSE).markers if marker.item["id"] == "district-77"]
    names = _under("br_pmsp_cge", CLOSE, markers=[Marker(before.x, before.y, "#ffffff", label="Santo Amaro")])
    [after] = [marker for marker in layer.render(CLOSE).markers if marker.item["id"] == "district-77"]
    assert after.y == before.y - 1 and names.shown
