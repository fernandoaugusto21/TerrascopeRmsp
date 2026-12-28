"""City weather of the municipality of São Paulo from its own weather centre, the
CGE (Centro de Gerenciamento de Emergências Climáticas), as a weather provider
(core entry point "terrascope.weather_providers", name "rmsp").

The current conditions come from the CGE station of the subprefeitura at the
place (the Sé, at the centre of the city, when the subprefeitura has none or its
outlines were not downloaded yet), the forecast from its extended forecast (today
and the next two days, with the conditions of the night, morning, afternoon and
evening, the humidity range and the rain potential "PT" of each part). The station
also gives the humidity, pressure, gust and the rain since its daily reset
(TerrascopeRmsp#53). The CGE publishes HTML pages only, no API: they are read by
their CSS classes.

CgeProvider has a higher priority (200) than TerrascopeBrCore's FederalProvider
(100), which covers every municipality of Brazil, and supersedes it: the capital
gets the CGE, with the fields it lacks filled by Open-Meteo, and INMET (CPTEC/INPE
as fallback) only when the CGE fails; the rest of Brazil gets INMET.
The municipality of a place, the INMET and CPTEC parsers and the shared helpers
come from terrascope_br_core.sources.weather_providers."""

from __future__ import annotations

import html
import json
import re
from datetime import datetime

import numpy as np

from terrascope.api import WeatherFetchError, WeatherProvider, WeatherReading

from terrascope_br_core.geo import inside
from terrascope_br_core.sources.weather_providers import (
    SAO_PAULO,
    SAO_PAULO_TIME,
    _number,
    _plain,
    _worst,
    cached_page,
    compass_degrees,
    municipality_at,
    period,
    wmo_code,
)

CGE_FORECAST_URL = "https://www.cgesp.org/v3/previsao_estendida.jsp"

CGE_STATION_URL = "https://www.cgesp.org/v3/estacao.jsp?POSTO={station}"

CGE_STATION = "503"                    # "Sé - CGE", the station at the centre of the city

CGE_CURRENT_SECONDS = 10 * 60          # how long a CGE page is reused

CGE_FORECAST_SECONDS = 30 * 60

def _strip(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())

def part_number(title: str) -> int | None:
    """Part of the day of a CGE title ("Madrug.", "Madrugada", "Manha"...), by its
    start, without accents; None when it is none of the four."""
    plain = _plain(title)
    for number, start in enumerate(("madrug", "manha", "tarde", "noite")):
        if plain.startswith(start):
            return number
    return None

# The CGE's rain potential ("PT") of a part of the day, from low to high.
RAIN_POTENTIALS = ("baixo", "moderado", "alto", "muito alto")

def _potential_rank(words: str) -> int:
    plain = _plain(words)
    return RAIN_POTENTIALS.index(plain) if plain in RAIN_POTENTIALS else -1

def parse_cge_forecast(page: str) -> list[dict]:
    """The days of the CGE extended forecast, as the core's forecast days, each
    with its "periods" ([(period, conditions)]) and the worst of them as code and
    summary, the humidity range and the rain potential: each part's in its
    "rain_potential", the highest of the day as its "rain_text". Raises ValueError
    when the page has no day."""
    days = []
    for block in page.split('class="col-previsao"')[1:]:
        found = re.search(r'data-prev">\s*(\d{1,2})/(\d{1,2})<br/>\s*<span class="ano">(\d{4})', block)
        if not found:
            continue
        day, month, year = (int(group) for group in found.groups())
        found_parts = [
            (_strip(name), _strip(conditions), _strip(potential))
            for name, conditions, potential in re.findall(
                r'<div class="cond-tempo">\s*<h1>(.*?)</h1>\s*<h2>(.*?)</h2>'
                r'(?:\s*<h2>\s*<strong>\s*PT:\s*</strong>(.*?)</h2>)?', block, flags=re.S)
        ]
        # A part whose title is not known is not drawn, but its conditions still count.
        periods = [{**period(part, conditions), "rain_potential": potential or None}
                   for name, conditions, potential in found_parts
                   if (part := part_number(name)) is not None]
        potentials = [potential for _name, _conditions, potential in found_parts if _potential_rank(potential) >= 0]
        humid_low = re.search(r'class="umid-min">([^<]*)<', block)
        humid_high = re.search(r'class="umid-max">([^<]*)<', block)
        code, summary = _worst([conditions for _name, conditions, _potential in found_parts])
        low = re.search(r'class="temp-min">([^<]*)<', block)
        high = re.search(r'class="temp-max">([^<]*)<', block)
        days.append({
            "date": f"{year:04d}-{month:02d}-{day:02d}",
            "code": code,
            "summary": summary,
            "tmin": _number(low.group(1)) if low else None,
            "tmax": _number(high.group(1)) if high else None,
            "precip": None, "pop": None, "wind": None, "gust": None,
            "sunrise": None, "sunset": None, "uv": None, "hours": [],
            "periods": periods,
            "humidity_min": _number(humid_low.group(1)) if humid_low else None,
            "humidity_max": _number(humid_high.group(1)) if humid_high else None,
            "rain_text": max(potentials, key=_potential_rank) if potentials else None,
        })
    if not days:
        raise ValueError("no day in the CGE forecast page")
    return days

def _station_value(page: str, label: str) -> str | None:
    """The value after `label` in the station tables, when the label is there once
    (an ambiguous label gives None, never another table's value)."""
    values = [
        _strip(value)
        for name, value in re.findall(r"<strong>(.*?)</strong></td>\s*<td[^>]*>(.*?)</td>", page, flags=re.S)
        if _strip(name).rstrip(":") == label
    ]
    return values[0] if len(values) == 1 else None

def _station_temperature(page: str) -> float | None:
    """The current temperature: the "Atual" row whose value is a temperature
    ("tempmedio"); the humidity, wind and pressure "Atual" rows are not. Exactly
    one such row, or None."""
    values = re.findall(
        r'<strong>Atual:</strong></td>\s*<td[^>]*>\s*<span class="tempmedio">([^<]*)<', page)
    return _number(values[0]) if len(values) == 1 else None

def _current_with_unit(page: str, unit: str) -> float | None:
    """The "Atual" row whose value ends with `unit` ("%" for the humidity, "hPa"
    for the pressure), when there is exactly one."""
    values = [
        _strip(value)
        for name, value in re.findall(r"<strong>(.*?)</strong></td>\s*<td[^>]*>(.*?)</td>", page, flags=re.S)
        if _strip(name).rstrip(":") == "Atual"
    ]
    found = [value for value in values if value.endswith(unit)]
    return _number(found[0]) if len(found) == 1 else None

def parse_cge_station(page: str, forecast: list[dict], now: datetime) -> dict:
    """Current conditions of a CGE station page, at `now` (São Paulo time). The
    conditions words come from the period of today's forecast (the station has no
    sky reading); a forecast that does not start today gives none. The page has no
    reading time, so `now` (the fetch) is given as the observation time. The
    humidity, pressure, gust and rain ("Per. Atual", since the station's reset) are
    set when the page has them. Raises ValueError without a temperature."""
    temperature = _station_temperature(page)
    if temperature is None:
        raise ValueError("no current temperature on the CGE station page")
    today = next((day for day in forecast if day.get("date") == now.date().isoformat()), None)
    parts = {part.get("part"): part.get("summary") for part in (today or {}).get("periods") or []
             if isinstance(part, dict)}
    summary = parts.get(min(3, max(0, now.hour // 6))) or (today or {}).get("summary")
    reading = {
        "temperature": temperature,
        "windspeed": _number(_station_value(page, "Velocidade")),
        "winddirection": compass_degrees(_station_value(page, "Direção")),
        "weathercode": wmo_code(summary) if summary else None,
        "summary": summary,
        "time": now.strftime("%Y-%m-%dT%H:%M"),
    }
    extra = {
        "humidity": _current_with_unit(page, "%"),
        "pressure": _current_with_unit(page, "hPa"),
        "gust": _number(_station_value(page, "Rajada")),
        "rain_mm": _number(_station_value(page, "Per. Atual")),
    }
    reading.update({name: value for name, value in extra.items() if value is not None})
    return reading

def region_at(latitude: float, longitude: float) -> tuple[str, str] | None:
    """(code, name) of the subprefeitura at a place, from the outlines the CGE
    layer keeps in the cache; None outside them, or before the layer downloaded
    them (no request is made here)."""
    from terrascope_rmsp import store
    try:
        regions = json.loads((store.read_bytes(store.path("cge", "subprefeituras.json")) or b"{}").decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    for code, region in regions.items() if isinstance(regions, dict) else ():
        try:
            rings = [np.asarray(ring, dtype=float) for ring in region.get("rings") or []]
        except (TypeError, ValueError, AttributeError):
            continue
        if rings and inside(rings, longitude, latitude):
            return code, str(region.get("name") or code)
    return None

def station_for(latitude: float, longitude: float) -> tuple[str, str]:
    """(station number, name to show) of the CGE station that stands for a place:
    the station of its subprefeitura (from the CGE's station list), or the Sé's."""
    from terrascope_rmsp.sources import cge
    found = region_at(latitude, longitude)
    if found is None or found[0] == "SE":
        return CGE_STATION, ""
    try:
        post = cge.parse_station_list(cached_page(cge.STATIONS_URL, cge.STATIONS_SECONDS)).get(found[0])
    except WeatherFetchError:
        post = None
    return (post, found[1]) if post else (CGE_STATION, "")

class CgeProvider(WeatherProvider):
    """São Paulo (the municipality): the CGE of the city hall."""

    name = "CGE"
    priority = 200
    supersedes = ("INMET",)   # Open-Meteo still fills the fields the CGE lacks (TerrascopeRmsp#53)

    def covers(self, latitude: float, longitude: float) -> bool:
        return municipality_at(latitude, longitude) == SAO_PAULO

    def fetch(self, latitude: float, longitude: float) -> WeatherReading:
        forecast, current, errors = [], None, []
        try:
            forecast = parse_cge_forecast(cached_page(CGE_FORECAST_URL, CGE_FORECAST_SECONDS))
        except (WeatherFetchError, ValueError) as error:
            errors.append(f"forecast: {error}")
        station, place = CGE_STATION, ""
        try:
            station, place = station_for(latitude, longitude)
            page = cached_page(CGE_STATION_URL.format(station=station), CGE_CURRENT_SECONDS)
            current = parse_cge_station(page, forecast, datetime.now(SAO_PAULO_TIME))
        except (WeatherFetchError, ValueError) as error:
            errors.append(f"station: {error}")
        if current is None and not forecast:
            raise WeatherFetchError("; ".join(errors))
        return WeatherReading(current=current, forecast=forecast,
                              current_source=f"CGE {place}" if current is not None and place else "")


def providers() -> list[WeatherProvider]:
    """Entry point of "terrascope.weather_providers"."""
    return [CgeProvider()]
