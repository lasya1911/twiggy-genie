"""Optional city-centre weather for discovery; never part of checkout safety rules."""
import asyncio
import math
import time
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta

import httpx
from commerce import CITIES

URL = 'https://api.open-meteo.com/v1/forecast'
RAIN = {51,53,55,56,57,61,63,65,66,67,80,81,82,95,96,99}
CODES = {0,1,2,3,45,48,71,73,75,77,85,86} | RAIN
CACHE = {}  # six fixed keys, no user information
LOCKS = {}

@dataclass(frozen=True)
class Weather:
    temperature: float
    code: int
    observed: str

    @property
    def label(self):
        if self.code in {95,96,99}: return 'thunderstorms'
        if self.code in RAIN: return 'rain or showers'
        if self.code in {71,73,75,77,85,86}: return 'snow'
        if self.code in {45,48}: return 'fog'
        return {0:'clear',1:'mostly clear',2:'partly cloudy',3:'cloudy'}[self.code]


def parse_current(payload, now=None):
    current = payload['current']
    temp, code, observed = current['temperature_2m'], current['weather_code'], current['time']
    if type(temp) not in (int,float) or not math.isfinite(temp) or not -60 <= temp <= 65:
        raise ValueError('Invalid temperature')
    if type(code) is not int or code not in CODES:
        raise ValueError('Unknown weather code')
    stamp = datetime.fromisoformat(observed)
    if stamp.tzinfo is None: stamp = stamp.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    if abs((now-stamp).total_seconds()) > 90*60:
        raise ValueError('Weather data is not current')
    return Weather(float(temp), code, stamp.astimezone(timezone.utc).isoformat())


async def fetch(city, transport=None):
    # Coordinates come exclusively from the public city-centre catalogue map.
    # No location permission, user ID, delivery address, token or allergies leave the app.
    lat, lon = CITIES[city]
    async with httpx.AsyncClient(timeout=2.5,follow_redirects=False,trust_env=False,transport=transport) as client:
        async def request():
            response = await client.get(URL, params={'latitude':lat,'longitude':lon,'current':'temperature_2m,weather_code','timezone':'UTC','temperature_unit':'celsius'})
            response.raise_for_status()
            return parse_current(response.json())
        return await asyncio.wait_for(request(),timeout=3)


async def current_weather(city):
    if city not in CITIES: return None
    lock = LOCKS.setdefault(city, asyncio.Lock())
    async with lock:
        now = time.monotonic()
        if city in CACHE and CACHE[city][0] > now: return CACHE[city][1]
        try:
            current = await fetch(city)
        except (httpx.HTTPError, asyncio.TimeoutError, ValueError, KeyError, TypeError, OverflowError):
            CACHE[city] = (time.monotonic()+60,None)
            return None
        CACHE[city] = (time.monotonic()+600,current)
        return current


def preferred_terms(weather):
    """Subjective meal inspiration, never nutrition or food-safety claims."""
    if weather.code in RAIN or weather.temperature <= 20:
        return 'warm comfort-food picks', ('khichdi','sambar','dal','vada','bhaji','paratha','rice','noodles','thali')
    if weather.temperature >= 30:
        return 'lighter meal picks for warm weather', ('salad','fruit custard','chaat','lemon rice','idli')
    return 'pleasant-weather picks', ()
