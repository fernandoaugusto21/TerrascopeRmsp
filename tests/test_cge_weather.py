"""The CGE weather provider for the municipality of São Paulo, ahead of TerrascopeBrCore's
INMET provider (CPTEC as fallback), which covers the rest of Brazil."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from terrascope import testing
from terrascope.layers.weather.providers import OpenMeteoProvider, WeatherReading, fetch_reading
from terrascope_br_core import store as core_store
from terrascope_br_core.net import SourceError
from terrascope_br_core.sources import ibge
from terrascope_br_core.sources import weather_providers as wp
from terrascope_rmsp.sources import cge_weather as cw

DATA = Path(__file__).parent / "data"
SP_CENTRE = (-23.55, -46.63)
GUARULHOS = (-23.45, -46.50)


def _read(name, encoding="utf-8"):
    return (DATA / name).read_text(encoding=encoding)


# ---- parsing (real pages and answers of 21/11/2026) -----------------------------

def test_cge_forecast_has_three_days_with_their_periods():
    days = cw.parse_cge_forecast(_read("cge_previsao_estendida.html"))
    assert [day["date"] for day in days] == ["2026-11-21", "2026-11-22", "2026-11-23"]
    today = days[0]
    assert (today["tmin"], today["tmax"]) == (21.0, 31.0)
    assert [part["part"] for part in today["periods"]] == [0, 1, 2, 3]
    assert [part["name"] for part in today["periods"]] == ["Overnight", "Morning", "Afternoon", "Night"]
    assert all(part["code"] == wp.wmo_code(part["summary"]) for part in today["periods"])
    assert today["summary"] == "Pancadas isoladas" and today["code"] == 80   # the worst period


def test_cge_parts_with_new_titles_still_count_for_the_day():
    page = _read("cge_previsao_estendida.html").replace("<h1>Madrug.</h1>", "<h1>Madrugada</h1>")
    page = page.replace("<h1>Tarde</h1>", "<h1>Entardecer</h1>")
    today = cw.parse_cge_forecast(page)[0]
    assert 0 in [part["part"] for part in today["periods"]]          # "Madrugada" is still the overnight
    assert 2 not in [part["part"] for part in today["periods"]]      # an unknown title is not drawn...
    assert today["code"] == 80                                       # ...but its conditions still count


def test_cge_station_gives_the_current_conditions():
    today = cw.parse_cge_forecast(_read("cge_previsao_estendida.html"))[0]
    now = cw.parse_cge_station(_read("cge_estacao_503.html"), [today], datetime(2026, 11, 21, 8, 30))
    assert now["temperature"] == 30.0 and now["windspeed"] == 10.8
    assert now["winddirection"] == 225.0                       # "SW"
    assert now["summary"] == "Nublado" and now["weathercode"] == 3   # the morning period
    assert now["time"] == "2026-11-21T08:30"


def test_cge_pages_without_data_are_errors():
    with pytest.raises(ValueError):
        cw.parse_cge_forecast("<html>manutenção</html>")
    with pytest.raises(ValueError):
        cw.parse_cge_station("<html></html>", [], datetime(2026, 11, 21))


# ---- where is a place ------------------------------------------------------------

def _square(code, west, south, east, north):
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    return {"type": "Feature", "properties": {"codarea": code},
            "geometry": {"type": "Polygon", "coordinates": [ring]}}


@pytest.fixture
def cache(tmp_path, monkeypatch):
    testing.patch_core(monkeypatch, cache_dir=tmp_path)
    ibge._parsed.clear()
    wp._found.clear()
    wp.clear_page_cache()
    wp._refused.clear()
    monkeypatch.delenv(wp.TOKEN_ENV, raising=False)
    testing.patch_core(monkeypatch, config_dir=tmp_path / "config")
    # The station readings of the fixtures are from 21/11/2026 19:00 UTC.
    monkeypatch.setattr(wp, "_now", lambda: datetime(2026, 11, 21, 19, 40, tzinfo=timezone.utc))
    # The outlines below are the only ones: a test that reaches for the real IBGE fails here.
    def no_download(url, file, *args, **kwargs):
        raise AssertionError(f"tried to download {url}")
    monkeypatch.setattr(ibge, "_download", no_download)
    # SP state; inside it the capital (a box round the centre) and Guarulhos to the north-east.
    # TerrascopeBrCore keeps the IBGE files, under its own cache folder.
    core_store.write_bytes(core_store.path("ibge", "ufs.geojson"), json.dumps(
        {"features": [_square("35", -53.0, -25.5, -44.0, -19.5)]}).encode())
    core_store.write_bytes(core_store.path("ibge", "mun-35-minima.geojson"), json.dumps({"features": [
        _square(wp.SAO_PAULO, -46.83, -24.0, -46.36, -23.48),
        _square("3518800", -46.6, -23.48, -46.3, -23.3),
    ]}).encode())
    return tmp_path


# ---- the providers ---------------------------------------------------------------

def _serve(monkeypatch, answers):
    """Make wp.get answer from `answers` ({url part: bytes or Exception})."""
    asked = []

    def fake_get(url, timeout, **kwargs):
        asked.append(url)
        for part, answer in answers.items():
            if part in url:
                if isinstance(answer, Exception):
                    raise answer
                return 200, answer, {}
        raise SourceError("HTTP 404")

    monkeypatch.setattr(wp, "get", fake_get)
    return asked


CGE_PAGES = {
    "previsao_estendida": (DATA / "cge_previsao_estendida.html").read_bytes(),
    "estacao.jsp": (DATA / "cge_estacao_503.html").read_bytes(),
}


def test_cge_answers_for_the_capital_only(cache, monkeypatch):
    _serve(monkeypatch, CGE_PAGES)
    cge = cw.CgeProvider()
    assert cge.covers(*SP_CENTRE) and not cge.covers(*GUARULHOS)
    reading = cge.fetch(*SP_CENTRE)
    assert reading.current["temperature"] == 30.0 and len(reading.forecast) == 3


def test_cge_station_down_still_gives_the_forecast(cache, monkeypatch):
    _serve(monkeypatch, {"previsao_estendida": CGE_PAGES["previsao_estendida"], "estacao.jsp": SourceError("HTTP 500")})
    reading = cw.CgeProvider().fetch(*SP_CENTRE)
    assert reading.current is None and reading.forecast


class _World(OpenMeteoProvider):
    def fetch(self, latitude, longitude):
        return WeatherReading(current={"temperature": 1.0, "weathercode": 0}, forecast=[{"date": "x"}],
                              current_source="Open-Meteo", forecast_source="Open-Meteo")


def test_the_chain_by_region(cache, monkeypatch):
    _serve(monkeypatch, {**CGE_PAGES, "apiprevmet3": (DATA / "inmet_previsao_3518800.json").read_bytes()})
    chain = [*cw.providers(), *wp.providers(), _World()]   # TerrascopeRmsp's, then TerrascopeBrCore's
    capital = fetch_reading(*SP_CENTRE, chain)
    assert (capital.current_source, capital.forecast_source) == ("CGE", "CGE")
    guarulhos = fetch_reading(*GUARULHOS, chain)
    assert (guarulhos.current_source, guarulhos.forecast_source) == ("Open-Meteo", "INMET")
    abroad = fetch_reading(-34.6, -58.4, chain)            # Buenos Aires: outside Brazil
    assert (abroad.current_source, abroad.forecast_source) == ("Open-Meteo", "Open-Meteo")


def test_the_capital_falls_back_to_inmet_when_the_cge_is_down(cache, monkeypatch):
    forecast = (DATA / "inmet_previsao_3518800.json").read_bytes().replace(b"3518800", wp.SAO_PAULO.encode())
    _serve(monkeypatch, {"previsao_estendida": SourceError("HTTP 503"), "estacao.jsp": SourceError("HTTP 503"),
                         f"previsao/{wp.SAO_PAULO}": forecast})
    chain = [*cw.providers(), *wp.providers(), _World()]
    capital = fetch_reading(*SP_CENTRE, chain)
    assert capital.forecast_source == "INMET"


# ---- review fixes ------------------------------------------------------------------


def test_the_current_words_need_a_forecast_for_today():
    days = cw.parse_cge_forecast(_read("cge_previsao_estendida.html"))
    page = _read("cge_estacao_503.html")
    late = cw.parse_cge_station(page, days, datetime(2026, 11, 24, 1, 0))   # the page still starts on the 21st
    assert late["summary"] is None and late["weathercode"] is None
    night = cw.parse_cge_station(page, days, datetime(2026, 11, 21, 23, 0))
    assert night["summary"] == "Pancadas isoladas"                       # "Noite"


def test_the_cge_clock_is_sao_paulo_time(cache, monkeypatch):
    _serve(monkeypatch, CGE_PAGES)
    seen = []
    real = cw.parse_cge_station
    monkeypatch.setattr(cw, "parse_cge_station", lambda page, forecast, now: seen.append(now) or real(page, forecast, now))
    cw.CgeProvider().fetch(*SP_CENTRE)
    assert seen[0].tzinfo is not None and seen[0].utcoffset() == wp.SAO_PAULO_TIME.utcoffset(seen[0])


def test_an_ambiguous_station_label_gives_nothing():
    page = _read("cge_estacao_503.html")
    assert cw._station_value(page, "Atual") is None                       # three "Atual" rows
    assert cw._station_value(page, "Velocidade") == "10.8 km/h"


# ---- INMET stations: current conditions, with and without a key -------------------

FORECAST = (DATA / "inmet_previsao_3518800.json").read_bytes()
NEAREST = (DATA / "inmet_proxima_3518800.json").read_bytes()
STATIONS = (DATA / "inmet_estacoes_T.json").read_bytes()
A701_HOURS = json.dumps([
    {"CD_ESTACAO": "A701", "DT_MEDICAO": "2026-11-21", "HR_MEDICAO": "1800", "TEM_INS": "28.4",
     "VEN_VEL": "2.0", "VEN_DIR": "300"},
    {"CD_ESTACAO": "A701", "DT_MEDICAO": "2026-11-21", "HR_MEDICAO": "1900", "TEM_INS": "29.6",
     "VEN_VEL": "2.5", "VEN_DIR": "310"},
    {"CD_ESTACAO": "A701", "DT_MEDICAO": "2026-11-21", "HR_MEDICAO": "2000", "TEM_INS": None},
]).encode()


class _OpenMeteo(OpenMeteoProvider):
    def fetch(self, latitude, longitude):
        return WeatherReading(current={"temperature": 25.0, "time": "2026-11-21T16:00"},
                              forecast=[{"date": "2026-11-21"}], current_source="Open-Meteo",
                              forecast_source="Open-Meteo")




# ---- TerrascopeRmsp#53: every field the CGE gives, its own station, INMET superseded ----


def test_cge_forecast_days_carry_humidity_and_rain_potential():
    first = cw.parse_cge_forecast(_read("cge_previsao_estendida.html"))[0]
    assert (first["humidity_min"], first["humidity_max"]) == (45, 95)
    assert [part["rain_potential"] for part in first["periods"]] == ["Baixo", "Baixo", "Moderado", "Baixo"]
    assert first["rain_text"] == "Moderado"                       # the highest of the day


def test_cge_station_carries_humidity_pressure_gust_and_rain():
    reading = cw.parse_cge_station(_read("cge_estacao_503.html"), [], datetime(2026, 11, 21, 8, 30))
    assert (reading["humidity"], reading["pressure"], reading["gust"], reading["rain_mm"]) == (55.8, 914.2, 19.6, 0.0)
    bare = cw.parse_cge_station(
        '<strong>Atual:</strong></td><td><span class="tempmedio">20.0 °C</span></td>', [], datetime(2026, 11, 21))
    assert not {"humidity", "pressure", "gust", "rain_mm"} & bare.keys()


def test_the_capital_does_not_ask_inmet(cache, monkeypatch):
    asked = _serve(monkeypatch, {**CGE_PAGES, "apiprevmet3": (DATA / "inmet_previsao_3518800.json").read_bytes()})
    reading = fetch_reading(*SP_CENTRE, [*cw.providers(), *wp.providers(), _World()])
    assert not any("apiprevmet3" in url or "estacao/proxima" in url for url in asked)
    assert reading.current_source == "CGE" and "INMET" not in reading.contributors


def _write_region(tmp_path, code, name, lat, lon):
    from terrascope_rmsp import store
    ring = [[lon - 0.01, lat - 0.01], [lon + 0.01, lat - 0.01], [lon + 0.01, lat + 0.01], [lon - 0.01, lat + 0.01],
            [lon - 0.01, lat - 0.01]]
    store.write_bytes(store.path("cge", "subprefeituras.json"),
                      json.dumps({code: {"name": name, "rings": [ring]}}).encode("utf-8"))


def test_a_place_gets_the_station_of_its_subprefeitura(cache, monkeypatch):
    place = (-23.567, -46.702)
    _write_region(cache, "PI", "Pinheiros", *place)
    asked = _serve(monkeypatch, {**CGE_PAGES, "estacoes-meteorologicas": (DATA / "cge_estacoes.html").read_bytes()})
    reading = cw.CgeProvider().fetch(*place)
    assert any("POSTO=1000635" in url for url in asked) and reading.current_source == "CGE Pinheiros"
    assert cw.region_at(*SP_CENTRE) is None


def test_without_the_outlines_the_station_is_the_se(cache, monkeypatch):
    asked = _serve(monkeypatch, CGE_PAGES)
    reading = cw.CgeProvider().fetch(*SP_CENTRE)
    assert any(f"POSTO={cw.CGE_STATION}" in url for url in asked) and reading.current_source == ""
    assert not any("estacoes-meteorologicas" in url for url in asked)
