from __future__ import annotations

import base64
import json
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, Signal

STATE_FILE = Path.home() / ".local" / "state" / "opencode" / "service.json"
USAGE_PATH = "/api/experimental/usage/limits"


class OpenCodeUsageProvider(QObject):
    """Reads the OpenCode Go allowance from the local OpenCode service."""

    updated = Signal(object)

    def __init__(self, cfg: dict):
        super().__init__()
        self._cfg = cfg
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._interval = max(15.0, float(cfg.get("opencode_poll_ms", 60000)) / 1000.0)
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="opencode-usage", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._poll()
            except Exception as exc:
                self._log(f"opencode usage error: {exc}")
            self._stop.wait(self._interval)

    def _poll(self) -> None:
        data = None
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            url = str(state.get("url") or "").rstrip("/")
            password = str(state.get("password") or "")
            if url and password:
                token = base64.b64encode(
                    f"opencode:{password}".encode("utf-8")
                ).decode("ascii")
                request = urllib.request.Request(
                    url + USAGE_PATH,
                    headers={"Authorization": f"Basic {token}", "Accept": "application/json"},
                )
                with urllib.request.urlopen(request, timeout=6) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                if isinstance(payload, dict):
                    data = payload.get("data")
        except Exception as exc:
            self._log(f"opencode usage unavailable: {exc}")
        self.updated.emit(data if isinstance(data, dict) else None)
