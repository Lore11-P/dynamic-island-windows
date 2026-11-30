from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request

from PySide6.QtCore import QObject, Signal

from ..i18n import language, t

WEATHER_URL = (
    "https://api.open-meteo.com/v1/forecast"
    "?latitude={lat}&longitude={lon}"
    "&current=temperature_2m,apparent_temperature,is_day,weather_code,"
    "wind_speed_10m,relative_humidity_2m&timezone=auto"
)
GEOCODE_URL = (
    "https://geocoding-api.open-meteo.com/v1/search"
    "?name={name}&count=1&language={lang}&format=json"
)
LOCATE_URL = "https://ipapi.co/json/"

DESCRIPTIONS = {
    0: "Sereno",
    1: "Prev. sereno",
    2: "Parz. nuvoloso",
    3: "Nuvoloso",
    45: "Nebbia",
    48: "Nebbia gelata",
    51: "Pioviggine",
    53: "Pioviggine",
    55: "Pioviggine",
    56: "Pioviggine gelata",
    57: "Pioviggine gelata",
    61: "Pioggia",
    63: "Pioggia",
    65: "Pioggia forte",
    66: "Pioggia gelata",
    67: "Pioggia gelata",
    71: "Neve",
    73: "Neve",
    75: "Neve forte",
    77: "Granelli di neve",
    80: "Rovesci",
    81: "Rovesci",
    82: "Rovesci forti",
    85: "Rovesci di neve",
    86: "Rovesci di neve",
    95: "Temporale",
    96: "Temporale",
    99: "Temporale",
}


def _icon(code: int, day: bool) -> str:
    if code == 0:
        return "sun" if day else "moon"
    if code in (1, 2):
        return "cloud-sun" if day else "cloud-moon"
    if code in (45, 48):
        return "cloud-fog"
    if code in (71, 73, 75, 77, 85, 86):
        return "cloud-snow"
    if code in (95, 96, 99):
        return "cloud-lightning"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        return "cloud-rain"
    return "cloud"


class WeatherProvider(QObject):
    """Current weather from Open-Meteo, located by city or approximate IP."""

    updated = Signal(object)

    def __init__(self, cfg: dict):
        super().__init__()
        self._cfg = cfg
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._interval = max(300.0, float(cfg.get("weather_poll_ms", 600000)) / 1000.0)
        self._place: tuple[float, float, str] | None = None
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="weather", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)

    def _run(self) -> None:
        while not self._stop.is_set():
            ok = False
            try:
                self._poll()
                ok = True
            except Exception as exc:
                self._log(f"weather error: {exc}")
            self._stop.wait(self._interval if ok else 120.0)

    def _poll(self) -> None:
        lat, lon, city = self._location()
        url = WEATHER_URL.format(lat=lat, lon=lon)
        payload = self._get_json(url)
        current = payload.get("current") if isinstance(payload, dict) else None
        if not isinstance(current, dict):
            return
        try:
            temp = float(current.get("temperature_2m"))
            code = int(current.get("weather_code") or 0)
        except (TypeError, ValueError):
            return
        day = bool(current.get("is_day", 1))
        feels = current.get("apparent_temperature")
        wind = current.get("wind_speed_10m")
        humidity = current.get("relative_humidity_2m")
        self.updated.emit({
            "temp": temp,
            "feels": float(feels) if feels is not None else None,
            "code": code,
            "desc": t(DESCRIPTIONS.get(code, "Meteo")),
            "icon": _icon(code, day),
            "city": city,
            "wind": float(wind) if wind is not None else None,
            "humidity": int(humidity) if humidity is not None else None,
            "at": time.time(),
        })

    def _location(self) -> tuple[float, float, str]:
        if self._place is not None:
            return self._place
        city = str(self._cfg.get("weather_city") or "").strip()
        try:
            lat = float(self._cfg.get("weather_lat"))
            lon = float(self._cfg.get("weather_lon"))
        except (TypeError, ValueError):
            lat = lon = None
        if lat is not None and lon is not None:
            self._place = (lat, lon, city)
            return self._place
        if city:
            payload = self._get_json(GEOCODE_URL.format(
                name=urllib.parse.quote(city), lang=language()))
            results = payload.get("results") if isinstance(payload, dict) else None
            if isinstance(results, list) and results:
                item = results[0]
                self._place = (
                    float(item["latitude"]), float(item["longitude"]),
                    str(item.get("name") or city),
                )
                return self._place
        payload = self._get_json(LOCATE_URL)
        if isinstance(payload, dict) and payload.get("latitude") is not None:
            self._place = (
                float(payload["latitude"]), float(payload["longitude"]),
                str(payload.get("city") or payload.get("region") or ""),
            )
            return self._place
        raise RuntimeError("posizione meteo non disponibile")

    @staticmethod
    def _get_json(url: str) -> dict:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "DynamicIsland/1.0", "Accept": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.loads(response.read().decode("utf-8"))
