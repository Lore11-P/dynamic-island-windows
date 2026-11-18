from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .. import config, platform

CREATE_NO_WINDOW = platform.CREATE_NO_WINDOW
PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
STOP_FILE = Path(tempfile.gettempdir()) / "dynamic_island_bt_stop"


class BluetoothProvider(QObject):
    updated = Signal(object)

    def __init__(self, cfg: dict):
        super().__init__()
        self._cfg = cfg
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._state = {"devices": [], "radio": "Unknown", "at": 0.0}
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if platform.IS_LINUX:
            self._thread = threading.Thread(target=self._run_linux, name="bluetoothctl", daemon=True)
            self._thread.start()
            return
        if not (config.SCRIPTS_DIR / "bluetooth_bridge.ps1").exists():
            self._log("bluetooth: bridge script missing")
            return
        try:
            STOP_FILE.unlink()
        except OSError:
            pass
        self._thread = threading.Thread(target=self._run, name="bluetooth-bridge", daemon=True)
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

    # ------------------------------------------------------------- linux
    def _run_linux(self) -> None:
        if shutil.which("bluetoothctl") is None:
            self._log("bluetooth: bluetoothctl non trovato")
            return
        interval = max(2.0, float(self._cfg.get("bluetooth_poll_ms", 5000)) / 1000.0)
        while not self._stop.is_set():
            try:
                self._poll_bluetoothctl()
            except Exception as exc:
                self._log(f"bluetooth error: {exc}")
            self._stop.wait(interval)

    def _bluetoothctl(self, args: list[str]) -> str:
        try:
            result = subprocess.run(
                ["bluetoothctl", "--timeout", "2", *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=6,
            )
        except Exception:
            return ""
        return result.stdout

    def _device_macs(self, args: list[str]) -> set[str]:
        macs: set[str] = set()
        for line in self._bluetoothctl(args).splitlines():
            parts = line.strip().split(" ", 2)
            if len(parts) >= 3 and parts[0] == "Device":
                macs.add(parts[1])
        return macs

    def _poll_bluetoothctl(self) -> None:
        show = self._bluetoothctl(["show"])
        if "Powered:" in show:
            radio = "On" if "Powered: yes" in show else "Off"
        else:
            radio = "Unknown"
        connected_macs = self._device_macs(["devices", "Connected"])
        paired_macs = self._device_macs(["devices", "Paired"])
        devices: list[dict] = []
        for line in self._bluetoothctl(["devices"]).splitlines():
            parts = line.strip().split(" ", 2)
            if len(parts) < 3 or parts[0] != "Device":
                continue
            address, name = parts[1].strip(), parts[2].strip()
            if not address or not name:
                continue
            connected = address in connected_macs
            paired = address in paired_macs
            if not connected and not paired:
                continue
            devices.append({
                "id": address,
                "name": name,
                "address": address,
                "connected": connected,
                "paired": paired,
                "status": "Connected" if connected else "Disconnected",
                "category": "Bluetooth",
            })
        devices.sort(key=lambda d: (not d["connected"], d["name"].lower()))
        if self._stop.is_set():
            return
        self._state = {"devices": devices, "radio": radio, "at": time.monotonic()}
        self.updated.emit(self._state)

    def _run(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                proc = subprocess.Popen(
                    [PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                     "-File", str(config.SCRIPTS_DIR / "bluetooth_bridge.ps1"),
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
                    devices = payload.get("devices") or []
                    if not isinstance(devices, list):
                        devices = []
                    self._state = {
                        "devices": [d for d in devices if isinstance(d, dict)],
                        "radio": payload.get("radio") or "Unknown",
                        "at": time.monotonic(),
                    }
                    self.updated.emit(self._state)
            except Exception as exc:
                self._log(f"bluetooth bridge error: {exc}")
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
