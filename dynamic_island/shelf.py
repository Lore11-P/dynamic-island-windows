from __future__ import annotations

import ctypes
import json
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from . import config

SHELF_TMP = Path(tempfile.gettempdir()) / "DynamicIsland" / "Shelf"
BOOT_MARKER = config.DATA_DIR / "shelf_boot.json"


def _boot_time() -> float:
    """Approximate epoch seconds of the last Windows boot."""
    try:
        ticks = ctypes.windll.kernel32.GetTickCount64()
        return time.time() - float(ticks) / 1000.0
    except Exception:
        return 0.0


def _clear_dir(path: Path) -> None:
    try:
        children = list(path.iterdir())
    except OSError:
        return
    for child in children:
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink()
        except OSError:
            pass


def prepare_temp_shelf() -> None:
    """Keep dropped files for the current boot only."""
    try:
        SHELF_TMP.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    boot = _boot_time()
    previous = 0.0
    try:
        raw = json.loads(BOOT_MARKER.read_text(encoding="utf-8"))
        previous = float(raw.get("boot") or 0.0)
    except Exception:
        previous = 0.0
    if previous and boot and abs(boot - previous) > 60.0:
        _clear_dir(SHELF_TMP)
    try:
        config.ensure_data_dir()
        BOOT_MARKER.write_text(json.dumps({"boot": boot}), encoding="utf-8")
    except OSError:
        pass


class FileShelf(QObject):
    """Small temporary shelf of files dropped on the island."""

    changed = Signal()
    copied = Signal(int)
    _copies_ready = Signal(object)

    def __init__(self, max_files: int = 20):
        super().__init__()
        self._max = max(1, int(max_files))
        self._files: list[dict] = []
        self._path = config.DATA_DIR / "files.json"
        self._copies_ready.connect(self._on_copies_ready)
        prepare_temp_shelf()
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8-sig"))
        except Exception:
            self._files = []
            return
        entries = raw.get("files") if isinstance(raw, dict) else raw
        out: list[dict] = []
        seen: set[str] = set()
        if isinstance(entries, list):
            for item in entries:
                if isinstance(item, dict):
                    path = item.get("path")
                    added = item.get("added") or 0
                else:
                    path = item
                    added = 0
                if not isinstance(path, str) or not path.strip():
                    continue
                try:
                    full = os.path.abspath(path)
                except Exception:
                    continue
                key = os.path.normcase(full)
                if key in seen or not os.path.exists(full):
                    continue
                seen.add(key)
                out.append({"path": full, "added": int(added)})
                if len(out) >= self._max:
                    break
        self._files = out
        self.save()

    def save(self) -> None:
        try:
            config.ensure_data_dir()
            self._path.write_text(
                json.dumps({"files": self._files}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def add(self, paths) -> int:
        added = 0
        for raw in paths:
            if not isinstance(raw, str) or not raw.strip():
                continue
            try:
                full = os.path.abspath(raw)
            except Exception:
                continue
            if not os.path.exists(full):
                continue
            key = os.path.normcase(full)
            if any(os.path.normcase(f["path"]) == key for f in self._files):
                continue
            self._files.insert(0, {"path": full, "added": int(time.time() * 1000)})
            added += 1
        if added:
            self._files = self._files[: self._max]
            self.save()
            self.changed.emit()
        return added

    def add_dropped(self, paths) -> None:
        """Copy the files into the temp shelf, then add the copies."""
        sources = [
            p for p in paths
            if isinstance(p, str) and p.strip() and os.path.exists(p)
        ]
        if not sources:
            return
        threading.Thread(
            target=self._copy_worker, args=(sources,), name="shelf-copy", daemon=True
        ).start()

    def _copy_worker(self, sources: list[str]) -> None:
        copies: list[str] = []
        for src in sources:
            try:
                dest = self._copy_into_temp(src)
            except Exception:
                dest = None
            if dest:
                copies.append(dest)
        if copies:
            self._copies_ready.emit(copies)

    def _on_copies_ready(self, copies: list[str]) -> None:
        added = self.add(copies)
        if added:
            self.copied.emit(added)

    def _copy_into_temp(self, src: str) -> str | None:
        source = Path(src)
        try:
            if source.parent == SHELF_TMP:
                return str(source)
        except OSError:
            pass
        SHELF_TMP.mkdir(parents=True, exist_ok=True)
        dest = SHELF_TMP / source.name
        index = 1
        while dest.exists():
            dest = SHELF_TMP / f"{source.stem} ({index}){source.suffix}"
            index += 1
        if source.is_dir():
            shutil.copytree(source, dest)
        else:
            shutil.copy2(source, dest)
        return str(dest)

    def remove(self, path: str) -> None:
        try:
            key = os.path.normcase(os.path.abspath(path))
        except Exception:
            return
        before = len(self._files)
        removed = [f for f in self._files if os.path.normcase(f["path"]) == key]
        self._files = [f for f in self._files if os.path.normcase(f["path"]) != key]
        if len(self._files) != before:
            for item in removed:
                self._delete_temp(item["path"])
            self.save()
            self.changed.emit()

    def clear(self) -> None:
        if self._files:
            for item in self._files:
                self._delete_temp(item["path"])
            self._files = []
            self.save()
            self.changed.emit()

    @staticmethod
    def _delete_temp(path: str) -> None:
        try:
            target = Path(path)
            if not target.is_relative_to(SHELF_TMP):
                return
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink()
        except (OSError, AttributeError, ValueError):
            pass

    def cleanup_temp(self) -> None:
        """Delete the temporary copies (called when Windows shuts down)."""
        _clear_dir(SHELF_TMP)
        keep: list[dict] = []
        for item in self._files:
            try:
                inside = Path(item["path"]).is_relative_to(SHELF_TMP)
            except (AttributeError, OSError):
                inside = str(item["path"]).lower().startswith(str(SHELF_TMP).lower())
            if not inside:
                keep.append(item)
        if len(keep) != len(self._files):
            self._files = keep
            self.save()
            self.changed.emit()

    def items(self) -> list[dict]:
        out: list[dict] = []
        for f in self._files:
            path = f["path"]
            exists = os.path.exists(path)
            is_dir = os.path.isdir(path)
            try:
                size = 0 if is_dir else os.path.getsize(path)
            except OSError:
                size = 0
            name = os.path.basename(path.rstrip("\\/")) or path
            ext = "" if is_dir else os.path.splitext(name)[1].lstrip(".").upper()
            out.append({
                "path": path,
                "name": name,
                "ext": ext[:5],
                "size": size,
                "is_dir": is_dir,
                "exists": exists,
                "added": f.get("added", 0),
            })
        return out
