"""City weather of the municipality of São Paulo from its own weather centre, the
CGE (Centro de Gerenciamento de Emergências Climáticas), as a weather provider
(core entry point "terrascope.weather_providers", name "rmsp").

The current conditions come from the CGE station at the Sé (centre of the city),
the forecast from its extended forecast (today and the next two days, with the
conditions of the night, morning, afternoon and evening). The CGE publishes HTML
pages only, no API: they are read by their CSS classes.

CgeProvider has a higher priority (200) than TerrascopeBrCore's FederalProvider
(100), which covers every municipality of Brazil: the capital gets the CGE, and
INMET (CPTEC/INPE as fallback) when the CGE fails; the rest of Brazil gets INMET.
The municipality of a place, the INMET and CPTEC parsers and the shared helpers
come from terrascope_br_core.sources.weather_providers."""

from __future__ import annotations

import html
import re
from datetime import datetime

from terrascope.layers.weather.city_weather import WeatherFetchError
from terrascope.layers.weather.providers import WeatherProvider, WeatherReading

from terrascope_br_core.sources.weather_providers import (
    SAO_PAULO,
    SAO_PAULO_TIME,
    _number,
    _page,
    _plain,
    _worst,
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

def parse_cge_forecast(page: str) -> list[dict]:
    """The days of the CGE extended forecast, as the core's forecast days, each
    with its "periods" ([(period, conditions)]) and the worst of them as code and
    summary. Raises ValueError when the page has no day."""
    days = []
    for block in page.split('class="col-previsao"')[1:]:
        found = re.search(r'data-prev">\s*(\d{1,2})/(\d{1,2})<br/>\s*<span class="ano">(\d{4})', block)
        if not found:
            continue
        day, month, year = (int(group) for group in found.groups())
        found_parts = [
            (_strip(name), _strip(conditions))
            for name, conditions in re.findall(
                r'<div class="cond-tempo">\s*<h1>(.*?)</h1>\s*<h2>(.*?)</h2>', block, flags=re.S)
        ]
        # A part whose title is not known is not drawn, but its conditions still count.
        periods = [period(part, conditions) for name, conditions in found_parts
                   if (part := part_number(name)) is not None]
        code, summary = _worst([conditions for _name, conditions in found_parts])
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

def parse_cge_station(page: str, forecast: list[dict], now: datetime) -> dict:
    """Current conditions of a CGE station page, at `now` (São Paulo time). The
    conditions words come from the period of today's forecast (the station has no
    sky reading); a forecast that does not start today gives none. The page has no
    reading time, so `now` (the fetch) is given as the observation time. Raises
    ValueError without a temperature."""
    temperature = _station_temperature(page)
    if temperature is None:
        raise ValueError("no current temperature on the CGE station page")
    today = next((day for day in forecast if day.get("date") == now.date().isoformat()), None)
    parts = {part.get("part"): part.get("summary") for part in (today or {}).get("periods") or []
             if isinstance(part, dict)}
    summary = parts.get(min(3, max(0, now.hour // 6))) or (today or {}).get("summary")
    return {
        "temperature": temperature,
        "windspeed": _number(_station_value(page, "Velocidade")),
        "winddirection": compass_degrees(_station_value(page, "Direção")),
        "weathercode": wmo_code(summary) if summary else None,
        "summary": summary,
        "time": now.strftime("%Y-%m-%dT%H:%M"),
    }

class CgeProvider(WeatherProvider):
    """São Paulo (the municipality): the CGE of the city hall."""

    name = "CGE"
    priority = 200

    def covers(self, latitude: float, longitude: float) -> bool:
        return municipality_at(latitude, longitude) == SAO_PAULO

    def fetch(self, latitude: float, longitude: float) -> WeatherReading:
        forecast, current, errors = [], None, []
        try:
            forecast = parse_cge_forecast(_page(CGE_FORECAST_URL, CGE_FORECAST_SECONDS))
        except (WeatherFetchError, ValueError) as error:
            errors.append(f"forecast: {error}")
        try:
            page = _page(CGE_STATION_URL.format(station=CGE_STATION), CGE_CURRENT_SECONDS)
            current = parse_cge_station(page, forecast, datetime.now(SAO_PAULO_TIME))
        except (WeatherFetchError, ValueError) as error:
            errors.append(f"station: {error}")
        if current is None and not forecast:
            raise WeatherFetchError("; ".join(errors))
        return WeatherReading(current=current, forecast=forecast)


def providers() -> list[WeatherProvider]:
    """Entry point of "terrascope.weather_providers"."""
    return [CgeProvider()]
