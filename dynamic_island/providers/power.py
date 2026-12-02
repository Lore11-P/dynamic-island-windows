from __future__ import annotations

import threading
import time

import psutil
from PySide6.QtCore import QObject, Signal


class PowerProvider(QObject):
    """Battery state from psutil; a desktop with no battery simply emits None."""

    updated = Signal(object)

    def __init__(self, cfg: dict | None = None):
        super().__init__()
        self._cfg = cfg or {}
        try:
            self._interval = max(
                1.0, float(self._cfg.get("power_poll_ms", 10000)) / 1000.0)
        except (TypeError, ValueError):
            self._interval = 10.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._signature: tuple | None = None
        self._payload: dict | None = None
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="power", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)

    def payload(self) -> dict | None:
        return self._payload

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._poll()
            except Exception as exc:
                self._log(f"power error: {exc}")
            self._stop.wait(self._interval)

    def _poll(self) -> None:
        battery = psutil.sensors_battery()
        if battery is None:
            signature = None
            payload = None
        else:
            percent = max(0, min(100, int(round(float(battery.percent)))))
            plugged = bool(battery.power_plugged)
            try:
                secsleft = int(battery.secsleft)
            except (TypeError, ValueError):
                secsleft = -1
            if secsleft < 0:
                secsleft = None
            charging = plugged and percent < 100
            signature = (percent, plugged, secsleft)
            payload = {
                "percent": percent,
                "plugged": plugged,
                "charging": charging,
                "secsleft": secsleft,
                "at": time.time(),
            }
        if signature == self._signature:
            return
        self._signature = signature
        self._payload = payload
        self.updated.emit(payload)
