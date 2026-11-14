from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .. import config

CREATE_NO_WINDOW = 0x08000000
PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
STOP_FILE = Path(tempfile.gettempdir()) / "dynamic_island_stop"


class MediaProvider(QObject):
    updated = Signal(object)

    def __init__(self, cfg: dict):
        super().__init__()
        self._cfg = cfg
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._state = {"active": None, "sessions": [], "at": time.monotonic()}
        self._clock_id = None
        self._clock_pos = 0.0
        self._clock_at = time.monotonic()
        self._clock_rate = 0.0
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if not (config.SCRIPTS_DIR / "smtc_bridge.ps1").exists():
            self._log("media: smtc_bridge.ps1 missing")
            return
        try:
            STOP_FILE.unlink()
        except OSError:
            pass
        self._thread = threading.Thread(target=self._run, name="media-bridge", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            STOP_FILE.write_text("", encoding="utf-8")
        except OSError:
            pass
        with self._lock:
            proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._thread:
            self._thread.join(2.0)

    def state(self) -> dict:
        return self._state

    def position_now(self) -> float:
        active = self._state.get("active")
        if not active:
            return 0.0
        pos = self._clock_pos + (time.monotonic() - self._clock_at) * self._clock_rate
        dur = float(active.get("durationSec") or 0.0)
        if dur > 0:
            pos = min(pos, dur)
        return max(0.0, pos)

    def action(self, name: str) -> None:
        script = config.SCRIPTS_DIR / "smtc_action.ps1"
        if not script.exists():
            return
        threading.Thread(target=self._action_worker, args=(name,), daemon=True).start()

    def _action_worker(self, name: str) -> None:
        try:
            subprocess.run(
                [PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(config.SCRIPTS_DIR / "smtc_action.ps1"), name],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=8, creationflags=CREATE_NO_WINDOW,
            )
        except Exception as exc:
            self._log(f"media action failed: {exc}")

    def _run(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                proc = subprocess.Popen(
                    [PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                     "-File", str(config.SCRIPTS_DIR / "smtc_bridge.ps1"),
                     "-ParentPid", str(os.getpid())],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                    creationflags=CREATE_NO_WINDOW,
                )
                with self._lock:
                    self._proc = proc
                backoff = 1.0
                assert proc.stdout is not None
                for line in proc.stdout:
                    if self._stop.is_set():
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not payload.get("ok", False):
                        continue
                    state = self._normalize(payload)
                    self._state = state
                    self.updated.emit(state)
            except Exception as exc:
                self._log(f"media bridge error: {exc}")
            finally:
                with self._lock:
                    proc, self._proc = self._proc, None
                if proc and proc.poll() is None:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
            if not self._stop.is_set():
                time.sleep(backoff)
                backoff = min(backoff * 1.6, 10.0)

    def _normalize(self, payload: dict) -> dict:
        sessions = [s for s in (payload.get("sessions") or []) if isinstance(s, dict)]
        aid = payload.get("activeId")

        def has_info(s: dict) -> bool:
            return bool((s.get("title") or "").strip() or (s.get("artist") or "").strip())

        active = None
        for s in sessions:
            if aid is not None and s.get("id") == aid:
                active = s
                break
        if active is not None and not has_info(active):
            for s in sessions:
                if has_info(s):
                    active = s
                    break
        if active is None:
            active = next((s for s in sessions if has_info(s)), sessions[0] if sessions else None)
        if active is not None:
            status = active.get("status") or "Closed"
            if status == "Closed" and not has_info(active):
                active = None
        self._update_clock(active)
        return {"active": active, "sessions": sessions, "at": time.monotonic()}

    def _update_clock(self, active) -> None:
        now = time.monotonic()
        if not active:
            self._clock_id = None
            self._clock_pos = 0.0
            self._clock_at = now
            self._clock_rate = 0.0
            return
        key = (active.get("id"), active.get("title"))
        reported = float(active.get("positionSec") or 0.0)
        playing = active.get("status") == "Playing"
        rate = 1.0 if playing else 0.0
        if key != self._clock_id:
            self._clock_id = key
            self._clock_pos = reported
            self._clock_at = now
            self._clock_rate = rate
            return
        predicted = self._clock_pos + (now - self._clock_at) * self._clock_rate
        error = reported - predicted
        if abs(error) > 2.5:
            self._clock_pos = reported
        else:
            self._clock_pos = predicted + error * 0.35
        self._clock_at = now
        self._clock_rate = rate
