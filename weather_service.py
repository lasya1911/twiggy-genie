"""Optional city-centre weather for discovery; never part of checkout safety rules."""
import asyncio
import math
import os
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta

import httpx
from commerce import CITIES

URL = 'https://api.open-meteo.com/v1/forecast'
WEATHERAPI_URL = 'https://api.weatherapi.com/v1/current.json'
logger = logging.getLogger(__name__)
PROVIDER_CODES = {1000:0, 1003:2, 1006:3, 1009:3, 1030:45, 1135:45, 1147:48}
for code in (1063,1072,1150,1153,1168,1171,1180,1183,1186,1189,1192,1195,1198,1201,1204,1207,1240,1243,1246,1249,1252):
    PROVIDER_CODES[code] = 61
for code in (1066,1069,1114,1117,1210,1213,1216,1219,1222,1225,1237,1255,1258,1261,1264):
    PROVIDER_CODES[code] = 71
for code in (1087,1273,1276,1279,1282):
    PROVIDER_CODES[code] = 95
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


def parse_weatherapi(payload, now=None):
    current = payload['current']
    epoch = current['last_updated_epoch']
    code = current['condition']['code']
    if type(epoch) is not int or type(code) is not int:
        raise ValueError('Invalid WeatherAPI observation')
    stamp = datetime.fromtimestamp(epoch, timezone.utc).isoformat()
    return parse_current({'current': {
        'temperature_2m': current['temp_c'],
        'weather_code': PROVIDER_CODES[code],
        'time': stamp,
    }}, now=now)


async def fetch(city, transport=None):
    # Only fixed public city-centre coordinates leave this app.
    lat, lon = CITIES[city]
    key = os.getenv('WEATHER_API_KEY', '').strip()
    providers = []
    if key:
        providers.append(('WeatherAPI', WEATHERAPI_URL,
                          {'key':key,'q':f'{lat},{lon}','aqi':'no'}, parse_weatherapi))
    providers.append(('Open-Meteo', URL,
                      {'latitude':lat,'longitude':lon,'current':'temperature_2m,weather_code',
                       'timezone':'UTC','temperature_unit':'celsius'}, parse_current))
    async with httpx.AsyncClient(timeout=4.5,follow_redirects=False,trust_env=False,transport=transport) as client:
        for name, url, params, parser in providers:
            async def request():
                response = await client.get(url, params=params)
                response.raise_for_status()
                return parser(response.json())
            try:
                return await asyncio.wait_for(request(), timeout=5)
            except (httpx.HTTPError, asyncio.TimeoutError, ValueError, KeyError, TypeError, OverflowError, OSError) as exc:
                # Never log exception text or request URLs: WeatherAPI keys are query parameters.
                logger.warning('Weather lookup failed: %s (%s)', name, type(exc).__name__)
        raise ValueError('Weather providers unavailable')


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
