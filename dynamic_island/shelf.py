from __future__ import annotations

import json
import os
import time

from PySide6.QtCore import QObject, Signal

from . import config


class FileShelf(QObject):
    """Small persistent shelf of files dropped on the island."""

    changed = Signal()

    def __init__(self, max_files: int = 20):
        super().__init__()
        self._max = max(1, int(max_files))
        self._files: list[dict] = []
        self._path = config.DATA_DIR / "files.json"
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

    def remove(self, path: str) -> None:
        try:
            key = os.path.normcase(os.path.abspath(path))
        except Exception:
            return
        before = len(self._files)
        self._files = [f for f in self._files if os.path.normcase(f["path"]) != key]
        if len(self._files) != before:
            self.save()
            self.changed.emit()

    def clear(self) -> None:
        if self._files:
            self._files = []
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
