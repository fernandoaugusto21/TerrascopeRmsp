"""Sabesp's supply sectors under pressure reduction (#25): reading the KMZ and its legend, the
cache rules (a day between checks, 304, 404, a blocked network), drawing, the info box and the
legend, and the draw order under the radar and the CGE regions."""

from __future__ import annotations

import io
import json
import time
import zipfile

import pytest

from terrascope import testing
from terrascope.api import View

from terrascope_rmsp import store
from terrascope_rmsp.sources import sabesp
from terrascope_br_core.net import SourceError

# The real file's quirks: an xsi: prefix that is never declared (a strict XML parser refuses it),
# the fields in an HTML table inside the description, every sector a MultiGeometry.
HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2">\n'
        '<Document id="x" xsi:schemaLocation="http://www.opengis.net/kml/2.2 x">\n<Folder>\n')
TAIL = "</Folder>\n</Document>\n</kml>\n"


def _square(west: float, south: float, size: float) -> str:
    points = [(west, south), (west + size, south), (west + size, south + size), (west, south + size), (west, south)]
    return " ".join(f"{lon},{lat},0" for lon, lat in points)


def _placemark(name: str, operation: str, regional: str, *squares: tuple[float, float, float]) -> str:
    polygons = "".join(
        f"<Polygon><outerBoundaryIs><LinearRing><coordinates>{_square(*square)}</coordinates>"
        "</LinearRing></outerBoundaryIs></Polygon>" for square in squares)
    return (f"<Placemark id=\"{name}\"><description><![CDATA[<html><body><table>"
            f"<tr><td></td></tr><tr><td><table>"
            f"<tr><td>Nome do Setor de Abastecimento</td><td>{name}</td></tr>"
            f"<tr bgcolor=\"#D4E4F3\"><td>Operação</td><td>{operation}</td></tr>"
            f"<tr><td>Regional</td><td>{regional}</td></tr>"
            f"</table></td></tr></table></body></html>]]></description>"
            f"<styleUrl>#PolyStyle00</styleUrl><MultiGeometry>{polygons}</MultiGeometry></Placemark>\n")


SIX = "6 horas - Redução de pressão das 22h às 4h"
EIGHT = "8 horas - Redução de pressão das 21h às 5h"
NONE = "0 horas - Sem redução de Pressão"
SECTORS = (
    _placemark("CAJAMAR - SÃO BENEDITO", SIX, "Norte", (-46.66, -23.58, 0.04)),
    _placemark("DERIVAÇÃO FAZENDINHA", EIGHT, "Oeste", (-46.62, -23.58, 0.04), (-46.70, -23.58, 0.02)),
    _placemark("VILA SEM REDUCAO", NONE, "Sul", (-46.66, -23.62, 0.04)),
    "<Placemark id=\"empty\"><description>no geometry</description></Placemark>\n",
)
LEGEND = json.dumps([
    {"operacao": "0 horas - Sem redução de Pressão", "fill": "#D8E2A5"},
    {"operacao": "6 horas - Redução de pressão das 22h às 4h", "fill": "#329ccf"},
    {"operacao": "8 horas - Redução de pressão das 21h às 5h", "fill": "#16379d"},
    {"operacao": "no hours here", "fill": "#ffffff"},
    {"operacao": "4 horas", "fill": "not a colour"},
    "not an entry",
]).encode()


def _kmz(*placemarks: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("doc.kml", HEAD + "".join(placemarks) + TAIL)
    return buffer.getvalue()


KMZ = _kmz(*SECTORS)
CITY = View(-46.63, -23.56, 256, 120, 40)


@pytest.fixture
def layer():
    made = sabesp.SabespSectorsLayer()
    made.enabled = True
    made.shown = True
    yield made
    store.path("sabesp", "setores.json").unlink(missing_ok=True)


def _fake_get(answers: dict, asked: list | None = None):
    def fake_get(url, timeout, min_gap=1.0, if_modified_since=None):
        if asked is not None:
            asked.append((url, if_modified_since))
        answer = answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer
    return fake_get


def _fetch(layer, monkeypatch, kmz=(200, KMZ, {"Last-Modified": "Thu, 24 Dec 2026 13:54:15 GMT"}),
           legend=(200, LEGEND, {}), asked=None):
    monkeypatch.setattr(sabesp, "get", _fake_get({sabesp.KMZ_URL: kmz, sabesp.LEGEND_URL: legend}, asked))
    layer.fetch()
    layer.reload()


# ---- reading ----------------------------------------------------------------------------

def test_the_kmz_gives_each_sector_with_its_fields_and_rings():
    sectors = sabesp.parse_kmz(KMZ)
    assert [sector["name"] for sector in sectors] == ["CAJAMAR - SÃO BENEDITO", "DERIVAÇÃO FAZENDINHA",
                                                       "VILA SEM REDUCAO"], "accents kept; no geometry, no sector"
    first, second, third = sectors
    assert (first["regional"], first["hours"], first["window"]) == ("Norte", 6, (22, 4))
    assert (second["hours"], second["window"], len(second["rings"])) == (8, (21, 5), 2)
    assert (third["hours"], third["window"]) == (0, None)


@pytest.mark.parametrize(("operation", "hours", "window"), [
    (SIX, 6, (22, 4)),
    ("4 horas - Redução de pressão de 0h até 4h", 4, (0, 4)),
    (NONE, 0, None),
    ("6 horas - Redu\ufffd\ufffdo de press\ufffdo das 22h \ufffds 4h", 6, (22, 4)),   # the GeoJSON's broken text
    ("", None, None),
])
def test_the_hours_and_window_come_from_the_operation_text(operation, hours, window):
    assert sabesp.operation_hours(operation) == hours
    assert sabesp.operation_window(operation) == window


def test_the_schedule_is_said_with_hours_and_window():
    assert sabesp.schedule_text(6, (22, 4)) == "22h–4h (6\u00a0h)"
    assert sabesp.schedule_text(0, None) == "no reduction"
    assert sabesp.schedule_text(None, None) == "no reduction"
    assert sabesp.schedule_text(5, None) == "5 h a day"
    with testing.in_language("pt_BR"):
        assert sabesp.schedule_text(0, None) == "sem redução"


def test_the_legend_file_gives_a_colour_per_operation_and_skips_odd_entries():
    assert sabesp.parse_legend(LEGEND) == {0: "#d8e2a5", 6: "#329ccf", 8: "#16379d"}
    with pytest.raises(ValueError):
        sabesp.parse_legend(b'{"not": "a list"}')


@pytest.mark.parametrize("body", [b"not a zip", b"<html>maintenance</html>"])
def test_a_file_that_is_not_a_kmz_is_an_error(body):
    with pytest.raises(ValueError):
        sabesp.parse_kmz(body)


def test_a_zip_without_a_kml_is_an_error():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("readme.txt", "no map")
    with pytest.raises(ValueError, match="no KML"):
        sabesp.parse_kmz(buffer.getvalue())


def test_rings_are_thinned():
    dense = [[-46.6 + index * 0.00001, -23.5] for index in range(100)] + [[-46.5, -23.4], [-46.6, -23.5]]
    kml = ("<Placemark><description></description><coordinates>"
           + " ".join(f"{lon},{lat},0" for lon, lat in dense) + "</coordinates></Placemark>")
    (sector,) = sabesp.parse_kmz(_kmz(kml))
    assert 4 <= len(sector["rings"][0]) < len(dense)


# ---- download and cache -------------------------------------------------------------------

def test_fetch_keeps_the_sectors_with_the_legend_colours(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    assert [sector["color"] for sector in layer.items] == ["#329ccf", "#16379d", "#d8e2a5"]
    assert [sector["name"] for sector in layer.items][:2] == ["Cajamar - São Benedito", "Derivação Fazendinha"]
    assert layer.data_time == pytest.approx(time.time(), abs=60)
    assert not layer.gone and not layer.has_problem()


def test_without_the_legend_file_the_known_colours_are_used(layer, monkeypatch):
    _fetch(layer, monkeypatch, legend=SourceError("HTTP 500"))
    assert [sector["color"] for sector in layer.items] == [sabesp.COLOURS[6], sabesp.COLOURS[8], sabesp.COLOURS[0]]


def test_an_unchanged_file_is_not_read_again(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    asked = []
    _fetch(layer, monkeypatch, kmz=(304, b"", {}), asked=asked)
    assert asked == [(sabesp.KMZ_URL, "Thu, 24 Dec 2026 13:54:15 GMT")]
    assert len(layer.items) == 3


def test_a_gone_file_means_no_sector_under_special_operation(layer, monkeypatch):
    _fetch(layer, monkeypatch, kmz=SourceError("HTTP 404"))
    assert layer.items == [] and layer.gone and not layer.has_problem()
    texts = [line.text for line in layer.legend_lines()]
    assert texts[-1] == "no sectors under special operation"


def test_an_empty_file_says_the_same(layer, monkeypatch):
    _fetch(layer, monkeypatch, kmz=(200, _kmz(), {}))
    assert layer.gone and layer.legend_lines()[-1].text == "no sectors under special operation"


def test_a_blocked_network_keeps_the_last_copy(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    monkeypatch.setattr(sabesp, "get", _fake_get({sabesp.KMZ_URL: SourceError("HTTP 403")}))
    with pytest.raises(SourceError):
        layer.fetch()
    layer.reload()
    assert len(layer.items) == 3


def test_a_broken_file_is_an_error_and_keeps_the_last_copy(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    monkeypatch.setattr(sabesp, "get", _fake_get({sabesp.KMZ_URL: (200, b"<html>maintenance</html>", {})}))
    with pytest.raises(SourceError, match="Sabesp sectors"):
        layer.fetch()
    layer.reload()
    assert len(layer.items) == 3


def test_nothing_is_downloaded_while_the_layer_is_off(layer):
    layer.shown = False
    assert not layer.is_due()
    layer.shown = True
    assert layer.is_due()


def test_the_layer_is_off_when_the_tab_opens():
    made = sabesp.SabespSectorsLayer()
    assert made.shown is False and made.toggle_key == "" and made.switch_action


# ---- drawing, info box, legend ---------------------------------------------------------

def test_sectors_are_tinted_in_their_colour_with_grey_outlines(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    render = layer.render(CITY)
    assert render.lines and any(line.strip("⠀ ") for line in render.lines)
    assert render.line_color == sabesp.OUTLINE_COLOR
    assert len(set(render.bg_cells.values())) >= 2, "a tint per operation"
    assert layer.drawn and render.markers == [], "no names below LABEL_MIN_ZOOM"


def test_names_show_from_the_label_zoom_without_touching(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    markers = layer.render(View(-46.63, -23.56, 1024, 200, 60)).markers
    assert {marker.label for marker in markers} >= {"Cajamar - São Benedito", "Derivação Fazendinha"}
    cells = [(marker.x + dx, marker.y) for marker in markers for dx in range(-1, len(marker.label) + 1)]
    spans = [{(marker.x + dx, marker.y) for dx in range(len(marker.label))} for marker in markers]
    assert all(not (a & b) for i, a in enumerate(spans) for b in spans[i + 1:])
    assert cells


def test_nothing_is_drawn_away_from_the_sectors(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    render = layer.render(View(-43.2, -22.9, 256, 120, 40))   # Rio de Janeiro
    assert render.lines is None and not render.bg_cells and not layer.drawn
    title, key = layer.legend_lines()                  # #42: the key follows the switch alone
    assert title.text == "Sanitation · pressure reduction (Sabesp)" and key.legend_items == layer.legend_key()


def test_a_click_inside_a_sector_selects_it_and_the_info_box_says_its_hours(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    layer.render(CITY)
    cell = CITY.to_cell(-46.64, -23.56)
    ((_distance, sector),) = layer.hit_test_all(*cell)
    assert sector["name"] == "Cajamar - São Benedito"
    layer.select(sector)
    rows = dict(layer.info_rows())
    assert rows["SECTOR"] == "Cajamar - São Benedito" and rows["REGIONAL"] == "Norte"
    assert rows["PRESSURE"] == "22h–4h (6\u00a0h)" and rows["SOURCE"] == "Sabesp"
    outside = CITY.to_cell(-46.50, -23.50)
    assert layer.hit_test_all(*outside) == []


def test_the_key_has_one_entry_per_operation_in_hour_order(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    layer.render(CITY)
    key = layer.legend_lines()[-1].legend_items
    assert [(colour, label) for _glyph, colour, label in key] == [
        ("#d8e2a5", "no reduction"), ("#329ccf", "22h–4h (6\u00a0h)"), ("#16379d", "21h–5h (8\u00a0h)")]


def test_sabesp_and_the_deliberation_are_credited_while_drawn(layer, monkeypatch):
    _fetch(layer, monkeypatch)
    assert layer.credits() == []
    layer.render(CITY)
    assert layer.credits() == ["Sectors: Sabesp (ARSESP Deliberation 1.864/2026)"]
    layer.toggle_shown()
    layer.render(CITY)
    assert layer.credits() == []


def test_the_sectors_are_drawn_under_the_warnings_the_radar_and_the_cge_regions():
    names = testing.layer_order()
    sectors = names.index("sabesp_pressao")
    assert names.index("br_municipios") < sectors < names.index("br_radar")
    assert sectors < names.index("br_pmsp_cge")
    # #43: an INMET warning is drawn over the sectors, under the city's own CGE regions and radar.
    assert sectors < names.index("br_inmet_alerts") < names.index("br_pmsp_cge")


def test_a_frame_of_the_whole_region_is_quick(layer, monkeypatch):
    """208 sectors in the real file: here a grid of them over the RMSP, drawn at the tab's view."""
    grid = [_placemark(f"S{row}-{col}", SIX, "Norte", (-46.95 + col * 0.04, -23.75 + row * 0.04, 0.04))
            for row in range(13) for col in range(16)]
    _fetch(layer, monkeypatch, kmz=(200, _kmz(*grid), {}))
    assert len(layer.items) == 208
    start = time.perf_counter()
    layer.render(View(-46.63, -23.55, 96, 180, 55))
    assert time.perf_counter() - start < 2.0
