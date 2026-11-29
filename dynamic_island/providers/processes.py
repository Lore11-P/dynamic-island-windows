from __future__ import annotations

import json
import subprocess
import threading
import time

import psutil
from PySide6.QtCore import QObject, Signal

from .. import platform

CREATE_NO_WINDOW = platform.CREATE_NO_WINDOW
PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
TOP_PER_METRIC = 12

GPU_SCRIPT = r"""
$ProgressPreference = 'SilentlyContinue'
$samples = (Get-Counter -Counter '\GPU Engine(*)\Utilization Percentage','\GPU Process Memory(*)\Local Usage' -MaxSamples 1 -ErrorAction SilentlyContinue).CounterSamples
$util = @{}
$mem = @{}
foreach ($s in $samples) {
  if ($s.Path -match 'pid_(\d+)') {
    $procId = [int]$Matches[1]
    if ($s.Path -like '*Utilization Percentage*') { $util[$procId] = [double]$util[$procId] + [double]$s.CookedValue }
    elseif ($s.Path -like '*Local Usage*') { $mem[$procId] = [double]$mem[$procId] + [double]$s.CookedValue }
  }
}
$rows = @()
foreach ($id in $util.Keys) { $rows += [pscustomobject]@{ pid = $id; gpu = [math]::Round($util[$id], 1); gpu_mem = [long]($mem[$id]) } }
foreach ($id in $mem.Keys) { if (-not $util.ContainsKey($id)) { $rows += [pscustomobject]@{ pid = $id; gpu = 0; gpu_mem = [long]($mem[$id]) } } }
$rows | ConvertTo-Json -Compress
"""


class ProcessesProvider(QObject):
    """Top processes by CPU, RAM, GPU and network activity."""

    updated = Signal(object)

    def __init__(self, cfg: dict):
        super().__init__()
        self._cfg = cfg
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._interval = max(1.5, float(cfg.get("processes_poll_ms", 2500)) / 1000.0)
        gpu_interval = max(self._interval, float(cfg.get("processes_gpu_poll_ms", 8000)) / 1000.0)
        self._gpu_every = max(1, int(round(gpu_interval / self._interval)))
        self._gpu: dict[int, tuple[float, int]] = {}
        self._gpu_ok = platform.IS_WINDOWS
        self._net_prev = None
        self._net_prev_at = 0.0
        self._net_rate = 0.0
        self._cores = max(1, psutil.cpu_count(logical=True) or 1)
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="processes", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)

    def _run(self) -> None:
        self._prime()
        cycle = 0
        while not self._stop.wait(self._interval):
            try:
                if cycle % self._gpu_every == 0:
                    self._read_gpu()
                self._poll()
            except Exception as exc:
                self._log(f"processes poll error: {exc}")
            cycle += 1

    def _prime(self) -> None:
        for proc in psutil.process_iter(["pid"]):
            try:
                proc.cpu_percent(None)
            except (psutil.Error, OSError):
                continue

    def _poll(self) -> None:
        connections = self._connection_counts()
        self._net_rate = self._network_rate()
        rows: list[dict] = []
        for proc in psutil.process_iter(["pid", "name", "memory_info"]):
            info = proc.info
            pid = int(info.get("pid") or 0)
            if pid <= 0:
                continue
            try:
                cpu = float(proc.cpu_percent(None)) / self._cores
                rss = int(info["memory_info"].rss)
            except (psutil.Error, OSError, KeyError, TypeError):
                continue
            gpu, gpu_mem = self._gpu.get(pid, (0.0, 0))
            rows.append({
                "pid": pid,
                "name": info.get("name") or f"PID {pid}",
                "cpu": max(0.0, min(100.0, cpu)),
                "ram": rss,
                "gpu": gpu,
                "gpu_mem": gpu_mem,
                "net": connections.get(pid, 0),
            })

        self.updated.emit({
            "items": self._select(rows),
            "count": len(rows),
            "net_rate": self._net_rate,
            "at": time.time(),
        })

    @staticmethod
    def _select(rows: list[dict]) -> list[dict]:
        selected: dict[int, dict] = {}
        for key in ("cpu", "ram", "gpu", "net"):
            ranked = sorted(
                rows,
                key=lambda r, k=key: (float(r.get(k) or 0.0), float(r.get("gpu_mem") or 0)),
                reverse=True,
            )[:TOP_PER_METRIC]
            for row in ranked:
                selected[row["pid"]] = row
        return list(selected.values())

    def _connection_counts(self) -> dict[int, int]:
        counts: dict[int, int] = {}
        try:
            for conn in psutil.net_connections(kind="inet"):
                if conn.pid:
                    counts[conn.pid] = counts.get(conn.pid, 0) + 1
        except (psutil.Error, OSError):
            pass
        return counts

    def _network_rate(self) -> float:
        now = time.monotonic()
        try:
            counters = psutil.net_io_counters()
            total = counters.bytes_sent + counters.bytes_recv
        except (psutil.Error, OSError):
            return self._net_rate
        rate = 0.0
        if self._net_prev is not None and now > self._net_prev_at:
            rate = max(0.0, total - self._net_prev) / (now - self._net_prev_at)
        self._net_prev = total
        self._net_prev_at = now
        return rate

    def _read_gpu(self) -> None:
        if platform.IS_WINDOWS and self._gpu_ok:
            try:
                proc = subprocess.run(
                    [PS, "-NoProfile", "-NonInteractive", "-Command", GPU_SCRIPT],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=20,
                    creationflags=CREATE_NO_WINDOW,
                )
                payload = next(
                    (line for line in reversed(proc.stdout.splitlines())
                     if line.strip().startswith("[")),
                    "",
                )
                if proc.returncode == 0 and payload:
                    rows = json.loads(payload)
                    if isinstance(rows, dict):
                        rows = [rows]
                    gpu: dict[int, tuple[float, int]] = {}
                    for row in rows if isinstance(rows, list) else []:
                        try:
                            gpu[int(row["pid"])] = (
                                max(0.0, min(100.0, float(row.get("gpu") or 0.0))),
                                max(0, int(row.get("gpu_mem") or 0)),
                            )
                        except (KeyError, TypeError, ValueError):
                            continue
                    if gpu:
                        self._gpu = gpu
                        return
                self._gpu_ok = False
                self._log("processes: GPU counters unavailable")
            except Exception as exc:
                self._log(f"processes GPU error: {exc}")
                return
        try:
            proc = subprocess.run(
                ["nvidia-smi", "--query-compute-apps=pid,used_memory",
                 "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=4,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception:
            return
        if proc.returncode != 0:
            return
        gpu = {}
        for line in proc.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) != 2:
                continue
            try:
                gpu[int(parts[0])] = (0.0, int(float(parts[1])) * 1024 * 1024)
            except ValueError:
                continue
        if gpu:
            self._gpu = gpu
