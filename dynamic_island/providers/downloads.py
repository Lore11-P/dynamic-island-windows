from __future__ import annotations

import os
import sqlite3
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


def _norm(path: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(path))
    except Exception:
        return str(path)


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
        self._browser_prev: dict[str, tuple[int, float]] = {}
        self._browser_active: dict[str, dict] = {}
        self._recent_completed: dict[str, float] = {}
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

    # ------------------------------------------------------------------ scan
    def _scan(self) -> None:
        now = time.time()
        browser_items, browser_current = self._browser_downloads(now)
        items: list[dict] = list(browser_items)
        current_ids: set[str] = set()
        seen: set[str] = set()

        try:
            entries = list(os.scandir(self._dir))
        except OSError:
            entries = []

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
                if _norm(entry.path) in browser_current:
                    continue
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
                    if dt > 0.15 and size >= prev[0]:
                        speed = (size - prev[0]) / dt
                current_ids.add(entry.path)
                base = name[: -len(suffix)] or name
                items.append({
                    "id": entry.path,
                    "kind": "download",
                    "name": base,
                    "path": entry.path,
                    "bytes": size,
                    "total": 0,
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
                    self._notify_completed({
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
                        self._notify_completed({
                            "kind": "download",
                            "name": final_name,
                            "path": str(final_path),
                            "bytes": int(size),
                        })

        self._update_browser_active(browser_items)

        for path in list(self._prev):
            if path not in current_ids and path not in seen:
                self._prev.pop(path, None)

        self._prev_active = current_ids
        if not self._primed:
            self._known.update(seen)
            self._primed = True

        items.sort(key=lambda x: x["mtime"], reverse=True)
        self.updated.emit({"items": items[:10], "dir": str(self._dir)})

    # --------------------------------------------------------------- browser
    def _browser_downloads(self, now: float) -> tuple[list[dict], set[str]]:
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        roots = [
            local / "Google" / "Chrome" / "User Data",
            local / "Microsoft" / "Edge" / "User Data",
            local / "BraveSoftware" / "Brave-Browser" / "User Data",
        ]
        items: list[dict] = []
        current: set[str] = set()
        keys: set[str] = set()
        seen_history: set[str] = set()

        for root in roots:
            if not root.is_dir():
                continue
            profiles = [root / "Default"] + sorted(root.glob("Profile *"))
            for profile in profiles:
                history = profile / "History"
                if not history.exists():
                    continue
                key_path = _norm(str(history))
                if key_path in seen_history:
                    continue
                seen_history.add(key_path)
                try:
                    con = sqlite3.connect(
                        f"file:{history.as_posix()}?immutable=1",
                        uri=True, timeout=0.5,
                    )
                    con.execute("PRAGMA query_only=1")
                    rows = con.execute(
                        "SELECT id, current_path, target_path, received_bytes, "
                        "total_bytes FROM downloads WHERE state = 0 ORDER BY id DESC"
                    ).fetchall()
                    con.close()
                except Exception:
                    try:
                        con.close()
                    except Exception:
                        pass
                    continue

                for row in rows:
                    try:
                        row_id, current_path, target_path, received, total = row
                    except (TypeError, ValueError):
                        continue
                    target = str(target_path or current_path or "")
                    if not target:
                        continue
                    received = int(received or 0)
                    total = int(total or 0)
                    progress = None
                    if total > 0:
                        progress = max(0.0, min(1.0, received / total))
                    name = Path(target).name
                    if not name:
                        continue
                    key = f"browser:{key_path}:{row_id}"
                    speed = 0.0
                    prev = self._browser_prev.get(key)
                    if prev:
                        dt = now - prev[1]
                        if dt > 0.15 and received >= prev[0]:
                            speed = (received - prev[0]) / dt
                    self._browser_prev[key] = (received, now)
                    keys.add(key)
                    if current_path:
                        current.add(_norm(str(current_path)))
                    items.append({
                        "id": key,
                        "kind": "download",
                        "name": name,
                        "path": target,
                        "bytes": received,
                        "total": total,
                        "speed": speed,
                        "progress": progress,
                        "mtime": now,
                    })

        for key in list(self._browser_prev):
            if key not in keys:
                self._browser_prev.pop(key, None)
        return items, current

    def _update_browser_active(self, browser_items: list[dict]) -> None:
        current_keys = {item["id"] for item in browser_items}
        for key, old in list(self._browser_active.items()):
            if key in current_keys:
                continue
            path = old.get("path") or ""
            try:
                exists = bool(path) and os.path.exists(path) and os.path.getsize(path) > 0
            except OSError:
                exists = False
            if exists:
                self._notify_completed({
                    "kind": "download",
                    "name": old.get("name") or os.path.basename(path),
                    "path": path,
                    "bytes": os.path.getsize(path),
                })
            self._browser_active.pop(key, None)
        for item in browser_items:
            self._browser_active[item["id"]] = item

    def _notify_completed(self, info: dict) -> None:
        path = info.get("path") or info.get("name") or ""
        key = _norm(path) if path else str(info.get("name") or "")
        now = time.time()
        if now - self._recent_completed.get(key, 0.0) < 20.0:
            return
        self._recent_completed[key] = now
        for old_key, stamp in list(self._recent_completed.items()):
            if now - stamp > 120.0:
                self._recent_completed.pop(old_key, None)
        self.completed.emit(info)
