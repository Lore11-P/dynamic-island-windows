from __future__ import annotations

import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import psutil
from PySide6.QtCore import QObject, Signal

from .. import platform

CREATE_NO_WINDOW = platform.CREATE_NO_WINDOW
TEMP_FILE = Path(tempfile.gettempdir()) / "DynamicIsland" / "cpu_temp.txt"
TEMP_MAX_AGE = 15.0


def _short_cpu_name() -> str:
    name = platform.cpu_name()
    if not name:
        return ""
    name = re.sub(r"\s+", " ", name).strip()
    name = re.sub(r"^(AMD|Intel|Intel\(R\))\s+", "", name)
    name = re.sub(r"\s+\d+-Core Processor.*$", "", name)
    name = re.sub(r"\s+CPU.*$", "", name)
    return name[:28]


class SystemProvider(QObject):
    updated = Signal(object)

    def __init__(self, cfg: dict):
        super().__init__()
        self._cfg = cfg
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._interval = max(1.0, float(cfg.get("system_poll_ms", 2000)) / 1000.0)
        self._cpu_name = _short_cpu_name()
        self._gpu_name = ""
        self._gpu_missing = False
        self._log = lambda *a: None
        psutil.cpu_percent(interval=None)

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="system", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self._poll()
            except Exception as exc:
                self._log(f"system poll error: {exc}")

    def _poll(self) -> None:
        cpu = float(psutil.cpu_percent(interval=None))
        mem = psutil.virtual_memory()
        gpu = gpu_temp = gpu_mem = None
        if not self._gpu_missing:
            gpu, gpu_temp, gpu_mem = self._nvidia()
        disk = None
        try:
            root = ("C:\\" if platform.IS_WINDOWS else "/")
            disk = psutil.disk_usage(root)
        except Exception:
            disk = None
        try:
            uptime = max(0.0, time.time() - psutil.boot_time())
        except Exception:
            uptime = 0.0
        self.updated.emit({
            "cpu": cpu,
            "cpu_temp": self._cpu_temp(),
            "gpu": gpu,
            "gpu_temp": gpu_temp,
            "gpu_mem": gpu_mem,
            "ram": float(mem.percent),
            "ram_used": int(mem.used),
            "ram_total": int(mem.total),
            "disk": float(disk.percent) if disk else None,
            "disk_free": int(disk.free) if disk else 0,
            "disk_total": int(disk.total) if disk else 0,
            "uptime": uptime,
            "cpu_name": self._cpu_name,
            "gpu_name": self._gpu_name,
            "at": time.time(),
        })

    def _nvidia(self) -> tuple[float | None, float | None, tuple[int, int] | None]:
        try:
            proc = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=4,
                creationflags=CREATE_NO_WINDOW,
            )
        except FileNotFoundError:
            self._gpu_missing = True
            return None, None, None
        except Exception:
            return None, None, None
        if proc.returncode != 0 or not proc.stdout.strip():
            return None, None, None
        parts = [p.strip() for p in proc.stdout.splitlines()[0].split(",")]
        if len(parts) < 5:
            return None, None, None
        try:
            name, util, temp, used, total = parts[:5]
            if not self._gpu_name:
                self._gpu_name = name
            return float(util), float(temp), (int(float(used)) * 1024 * 1024,
                                             int(float(total)) * 1024 * 1024)
        except ValueError:
            return None, None, None

    def _cpu_temp(self) -> float | None:
        if platform.IS_LINUX:
            return self._linux_cpu_temp()
        try:
            stat = TEMP_FILE.stat()
        except OSError:
            return None
        if time.time() - stat.st_mtime > TEMP_MAX_AGE:
            return None
        try:
            value = float(TEMP_FILE.read_text(encoding="ascii").strip().replace(",", "."))
        except (OSError, ValueError):
            return None
        if 0.0 < value < 130.0:
            return value
        return None

    @staticmethod
    def _linux_cpu_temp() -> float | None:
        cpu_keys = ("coretemp", "k10temp", "zenpower", "cpu", "soc", "k8temp", "x86_pkg")
        best: float | None = None

        def read_inputs(directory: Path) -> None:
            nonlocal best
            for sensor in directory.glob("temp*_input"):
                try:
                    value = float(sensor.read_text(encoding="utf-8").strip()) / 1000.0
                except (OSError, ValueError):
                    continue
                if 5.0 < value < 130.0 and (best is None or value > best):
                    best = value

        for hwmon in Path("/sys/class/hwmon").glob("hwmon*"):
            try:
                label = (hwmon / "name").read_text(encoding="utf-8").strip().lower()
            except OSError:
                continue
            if any(key in label.replace("-", "_") for key in cpu_keys):
                read_inputs(hwmon)
        if best is not None:
            return best
        for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
            try:
                label = (zone / "type").read_text(encoding="utf-8").strip().lower()
                if not any(key in label for key in (*cpu_keys, "acpitz", "package")):
                    continue
                value = float((zone / "temp").read_text(encoding="utf-8").strip()) / 1000.0
            except (OSError, ValueError):
                continue
            if 5.0 < value < 130.0 and (best is None or value > best):
                best = value
        return best
