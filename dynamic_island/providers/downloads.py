from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

PARTIAL_SUFFIXES = (
    ".crdownload", ".part", ".download", ".opdownload", ".partial",
    ".aria2", ".!ut", ".filepart", ".td", ".tmp",
)
STALE_AFTER = 20 * 60
MIN_COMPLETE_BYTES = 200 * 1024


class DownloadsProvider(QObject):
    updated = Signal(object)
    completed = Signal(object)

    def __init__(self, cfg: dict, downloads_dir: Path | None = None):
        super().__init__()
        self._cfg = cfg
        self._dir = Path(downloads_dir or (Path.home() / "Downloads"))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._prev: dict[str, tuple[int, float]] = {}
        self._prev_active: set[str] = set()
        self._known: set[str] = set()
        self._primed = False
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if not self._dir.exists():
            self._log(f"downloads: {self._dir} does not exist")
            return
        self._thread = threading.Thread(target=self._run, name="downloads", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)

    def _run(self) -> None:
        interval = max(0.4, float(self._cfg.get("downloads_poll_ms", 1000)) / 1000.0)
        while not self._stop.wait(interval):
            try:
                self._scan()
            except Exception as exc:
                self._log(f"downloads scan error: {exc}")

    def _scan(self) -> None:
        now = time.time()
        items: list[dict] = []
        current_ids: set[str] = set()
        seen: set[str] = set()

        try:
            entries = list(os.scandir(self._dir))
        except OSError:
            return

        for entry in entries:
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
            except OSError:
                continue
            name = entry.name
            low = name.lower()
            seen.add(entry.path)

            suffix = next((s for s in PARTIAL_SUFFIXES if low.endswith(s)), None)
            if suffix:
                try:
                    st = entry.stat()
                except OSError:
                    continue
                if now - st.st_mtime > STALE_AFTER:
                    continue
                size = int(st.st_size)
                if size <= 0:
                    continue
                prev = self._prev.get(entry.path)
                speed = 0.0
                if prev:
                    dt = now - prev[1]
                    if dt > 0.15:
                        inst = max(0.0, (size - prev[0]) / dt)
                        if size >= prev[0]:
                            speed = inst
                        else:
                            speed = 0.0
                current_ids.add(entry.path)
                base = name[: -len(suffix)] or name
                items.append({
                    "id": entry.path,
                    "kind": "download",
                    "name": base,
                    "path": entry.path,
                    "bytes": size,
                    "speed": speed,
                    "progress": None,
                    "mtime": st.st_mtime,
                })
                self._prev[entry.path] = (size, now)

            if not self._primed:
                continue

            if not suffix:
                try:
                    st = entry.stat()
                except OSError:
                    continue
                if entry.path in self._known:
                    continue
                self._known.add(entry.path)
                if (now - st.st_mtime < 6.0 and st.st_size >= MIN_COMPLETE_BYTES
                        and not name.startswith("~$")):
                    self.completed.emit({
                        "kind": "download",
                        "name": name,
                        "path": entry.path,
                        "bytes": int(st.st_size),
                    })

        if self._primed:
            for gone in self._prev_active - current_ids:
                if not os.path.exists(gone):
                    base = os.path.basename(gone)
                    low = base.lower()
                    suffix = next((s for s in PARTIAL_SUFFIXES if low.endswith(s)), None)
                    final_name = base[: -len(suffix)] if suffix else base
                    final_path = self._dir / final_name
                    if final_path.exists():
                        try:
                            size = final_path.stat().st_size
                        except OSError:
                            size = 0
                        self.completed.emit({
                            "kind": "download",
                            "name": final_name,
                            "path": str(final_path),
                            "bytes": int(size),
                        })

        for path in list(self._prev):
            if path not in current_ids and path not in seen:
                self._prev.pop(path, None)

        self._prev_active = current_ids
        if not self._primed:
            self._known.update(seen)
            self._primed = True

        items.sort(key=lambda x: x["mtime"], reverse=True)
        self.updated.emit({"items": items[:10], "dir": str(self._dir)})
