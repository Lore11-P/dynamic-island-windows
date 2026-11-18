from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import unquote

from PySide6.QtCore import QObject, Signal

from .. import config, platform

CREATE_NO_WINDOW = platform.CREATE_NO_WINDOW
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
        self._player = ""
        self._clock_id = None
        self._clock_pos = 0.0
        self._clock_at = time.monotonic()
        self._clock_rate = 0.0
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if platform.IS_LINUX:
            self._thread = threading.Thread(target=self._run_linux, name="media-mpris", daemon=True)
            self._thread.start()
            return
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
        if platform.IS_LINUX:
            self._linux_action(name)
            return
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

    # ------------------------------------------------------------- linux
    def _run_linux(self) -> None:
        if shutil.which("playerctl") is None:
            self._log("media: playerctl non trovato (sudo apt install playerctl)")
            return
        interval = max(0.4, float(self._cfg.get("media_poll_ms", 700)) / 1000.0)
        while not self._stop.is_set():
            try:
                self._poll_playerctl()
            except Exception as exc:
                self._log(f"media playerctl error: {exc}")
            self._stop.wait(interval)

    def _playerctl(self, args: list[str]) -> str:
        try:
            result = subprocess.run(
                ["playerctl", *args], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=2,
            )
        except Exception:
            return ""
        return result.stdout.strip() if result.returncode == 0 else ""

    def _poll_playerctl(self) -> None:
        rows = self._playerctl([
            "-a", "metadata", "--format",
            "{{playerName}}\t{{status}}\t{{xesam:title}}\t{{xesam:artist}}"
            "\t{{xesam:album}}\t{{mpris:length}}\t{{mpris:artUrl}}",
        ]).splitlines()
        entries = []
        for line in rows:
            parts = (line.split("\t") + [""] * 7)[:7]
            if parts[0]:
                entries.append(parts)
        chosen = next((entry for entry in entries if entry[1] == "Playing"), None)
        if chosen is None and self._player:
            chosen = next((entry for entry in entries if entry[0] == self._player), None)
        if chosen is None and entries:
            chosen = entries[0]

        active = None
        if chosen is not None:
            name, status, title, artist, album, length, art = chosen
            self._player = name
            try:
                duration = float(length) / 1_000_000.0
            except ValueError:
                duration = 0.0
            position_text = self._playerctl(["-p", name, "position"])
            try:
                position = float(position_text) if position_text else None
            except ValueError:
                position = None
            if title or artist or status == "Playing":
                active = {
                    "id": name,
                    "app": name,
                    "title": title,
                    "artist": artist,
                    "album": album,
                    "status": status or "Stopped",
                    "positionSec": position,
                    "durationSec": duration,
                    "thumb": self._linux_art(art),
                }
        self._update_clock(active)
        if self._stop.is_set():
            return
        state = {
            "active": active,
            "sessions": [active] if active else [],
            "at": time.monotonic(),
        }
        self._state = state
        self.updated.emit(state)

    @staticmethod
    def _linux_art(url: str) -> str | None:
        if not url.startswith("file://"):
            return None
        raw = unquote(url[7:])
        if raw.startswith("localhost/"):
            raw = raw[len("localhost"):]
        path = Path(raw)
        return str(path) if path.is_file() else None

    def _linux_action(self, name: str) -> None:
        command = {"playpause": "play-pause", "next": "next", "prev": "previous"}.get(name)
        if not command:
            return
        attempts = []
        if self._player:
            attempts.append(["playerctl", "-p", self._player, command])
        attempts.append(["playerctl", command])
        for args in attempts:
            try:
                result = subprocess.run(
                    args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=2,
                )
            except Exception:
                continue
            if result.returncode == 0:
                return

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
        playing = active.get("status") == "Playing"
        rate = 1.0 if playing else 0.0
        raw = active.get("positionSec")
        if raw is None:
            if key != self._clock_id:
                self._clock_id = key
                self._clock_pos = 0.0
            self._clock_at = now
            self._clock_rate = rate
            return
        reported = float(raw)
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
