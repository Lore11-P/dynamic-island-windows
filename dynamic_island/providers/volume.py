"""Master volume via pycaw, polled in the GUI thread.

The HUD is volume-only: Windows desktop brightness needs a dependency we do
not ship, so brightness() is always None and brightness_supported is False.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, QTimer, Signal

try:
    from pycaw.pycaw import AudioUtilities
except Exception:  # missing pycaw or COM on non-Windows
    AudioUtilities = None


def _open_endpoint():
    if AudioUtilities is None:
        return None
    return AudioUtilities.GetSpeakers().EndpointVolume


class VolumeProvider(QObject):
    updated = Signal(object)
    brightness_supported = False

    def __init__(self, cfg: dict | None = None, endpoint=None):
        super().__init__()
        self._cfg = cfg or {}
        try:
            interval = max(50, int(self._cfg.get("volume_poll_ms", 250)))
        except (TypeError, ValueError):
            interval = 250
        self._endpoint = endpoint
        if self._endpoint is None:
            try:
                self._endpoint = _open_endpoint()
            except Exception:
                self._endpoint = None
        self._available = self._endpoint is not None
        self._retry_at = 0.0
        self._backoff = 2.0
        self._polls = 0
        self._timer = QTimer(self)
        self._timer.setInterval(interval)
        self._timer.timeout.connect(self._poll)
        self._last: tuple[int, bool] | None = None
        self._expected: tuple[int, bool] | None = None
        self._payload: dict = {"level": 0, "muted": False, "at": 0.0}
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    @property
    def available(self) -> bool:
        return self._available

    def start(self) -> None:
        # Keep polling even while the endpoint is missing: a headphone or
        # speaker switch must recover without an app restart.
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def payload(self) -> dict:
        return self._payload

    def set_level(self, level: int) -> bool:
        if not self._available or self._endpoint is None:
            return False
        try:
            value = max(0, min(100, int(level)))
        except (TypeError, ValueError):
            return False
        try:
            self._endpoint.SetMasterVolumeLevelScalar(value / 100.0, None)
            try:
                muted = bool(self._endpoint.GetMute())
            except Exception:
                muted = self._last[1] if self._last else False
        except Exception as exc:
            self._log(f"volume set error: {exc}")
            return False
        self._expected = (value, muted)
        return True

    def brightness(self) -> int | None:
        """Desktop brightness is not available without an extra dependency."""
        return None

    def _poll(self) -> None:
        if self._endpoint is None:
            now = time.monotonic()
            if now < self._retry_at:
                return
            try:
                self._endpoint = _open_endpoint()
            except Exception:
                self._endpoint = None
            if self._endpoint is None:
                self._schedule_retry()
                return
        try:
            level = int(round(float(self._endpoint.GetMasterVolumeLevelScalar()) * 100))
            muted = bool(self._endpoint.GetMute())
        except Exception as exc:
            self._endpoint = None
            self._available = False
            self._schedule_retry()
            self._log(f"volume endpoint error: {exc}")
            return
        self._available = True
        self._backoff = 2.0
        self._polls += 1
        if self._polls % 20 == 0:
            try:
                candidate = _open_endpoint()
            except Exception:
                candidate = None
            if candidate is not None:
                self._endpoint = candidate
        level = max(0, min(100, level))
        if self._expected == (level, muted):
            self._expected = None
            self._last = (level, muted)
            return
        self._expected = None
        if (level, muted) == self._last:
            return
        self._last = (level, muted)
        self._payload = {"level": level, "muted": muted, "at": time.time()}
        self.updated.emit(self._payload)

    def _schedule_retry(self) -> None:
        self._retry_at = time.monotonic() + self._backoff
        self._backoff = min(10.0, self._backoff * 2.0)
