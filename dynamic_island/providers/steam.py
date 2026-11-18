from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .. import platform

_PAIR_RE = re.compile(r'"([^"]+)"\s+"([^"]*)"')
_PATH_RE = re.compile(r'"path"\s+"([^"]+)"')
STALE_DOWNLOAD_S = 10 * 60


def _find_steam() -> Path | None:
    env = os.environ.get("STEAM_PATH")
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env))
    if platform.IS_WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                value, _ = winreg.QueryValueEx(key, "SteamPath")
                if value:
                    candidates.append(Path(value))
        except Exception:
            pass
    candidates.extend(platform.steam_roots())
    for c in candidates:
        try:
            if (c / "steamapps").is_dir():
                return c
        except OSError:
            continue
    return None


def _parse_acf(path: Path) -> dict[str, str]:
    """Read only the top-level keys of AppState (nested sections are ignored)."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    out: dict[str, str] = {}
    depth = 0
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        while s.startswith("}"):
            depth -= 1
            s = s[1:].strip()
        if not s:
            continue
        if s == "{":
            depth += 1
            continue
        match = _PAIR_RE.match(s)
        if match:
            if depth == 1:
                out[match.group(1)] = match.group(2)
            rest = s[match.end():].strip()
            if rest.startswith("{"):
                depth += 1
            continue
        if s.endswith("{"):
            depth += 1
    return out


def _libraries(root: Path) -> list[Path]:
    try:
        libs = [root.resolve()]
    except OSError:
        libs = [root]
    vdf = root / "steamapps" / "libraryfolders.vdf"
    try:
        text = vdf.read_text(encoding="utf-8", errors="replace")
        for raw in _PATH_RE.findall(text):
            p = Path(raw.replace("\\\\", "\\"))
            try:
                p = p.resolve()
            except OSError:
                pass
            if p not in libs:
                libs.append(p)
    except OSError:
        pass
    return libs


class SteamProvider(QObject):
    updated = Signal(object)
    completed = Signal(object)

    def __init__(self, cfg: dict):
        super().__init__()
        self._cfg = cfg
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._root: Path | None = None
        self._prev: dict[str, tuple[int, float]] = {}
        self._prev_active: set[str] = set()
        self._primed = False
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        self._root = _find_steam()
        if not self._root:
            self._log("steam: install not found")
            return
        self._thread = threading.Thread(target=self._run, name="steam", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)

    def _run(self) -> None:
        interval = max(0.8, float(self._cfg.get("steam_poll_ms", 2000)) / 1000.0)
        while not self._stop.wait(interval):
            try:
                self._scan()
            except Exception as exc:
                self._log(f"steam scan error: {exc}")

    def _scan(self) -> None:
        if not self._root:
            return
        now = time.time()
        items: list[dict] = []
        current: set[str] = set()

        for lib in _libraries(self._root):
            apps = lib / "steamapps"
            if not apps.is_dir():
                continue
            try:
                manifests = list(apps.glob("appmanifest_*.acf"))
            except OSError:
                continue
            for manifest in manifests:
                data = _parse_acf(manifest)
                if not data:
                    continue
                appid = data.get("appid") or manifest.stem.replace("appmanifest_", "")
                name = data.get("name") or f"App {appid}"
                try:
                    state = int(data.get("StateFlags", "0") or 0)
                    downloaded = int(data.get("BytesDownloaded", "0") or 0)
                    total = int(data.get("BytesToDownload", "0") or 0)
                except ValueError:
                    continue

                try:
                    manifest_mtime = manifest.stat().st_mtime
                except OSError:
                    manifest_mtime = 0.0
                downloading_dir = apps / "downloading" / str(appid)
                download_mtime = 0.0
                if downloading_dir.is_dir():
                    try:
                        download_mtime = downloading_dir.stat().st_mtime
                    except OSError:
                        pass
                    try:
                        with os.scandir(downloading_dir) as entries:
                            for index, entry in enumerate(entries):
                                if index >= 64:
                                    break
                                try:
                                    download_mtime = max(download_mtime, entry.stat().st_mtime)
                                except OSError:
                                    continue
                    except OSError:
                        pass

                folder = apps / "common" / (data.get("installdir") or name)
                active = total > 0 and downloaded < total and (
                    bool(state & 2) or downloading_dir.is_dir() or bool(state & 8)
                )
                newest = max(manifest_mtime, download_mtime)
                if active and newest > 0 and (now - newest) > STALE_DOWNLOAD_S:
                    active = False
                if not active:
                    finished = bool(state & 4) or (total > 0 and downloaded >= total)
                    if self._primed and appid in self._prev_active and finished:
                        self.completed.emit({
                            "kind": "steam",
                            "name": name,
                            "appid": appid,
                            "path": str(folder),
                            "bytes": downloaded,
                        })
                    continue

                speed = 0.0
                prev = self._prev.get(appid)
                if prev:
                    dt = now - prev[1]
                    if dt > 0.15 and downloaded >= prev[0]:
                        speed = (downloaded - prev[0]) / dt
                self._prev[appid] = (downloaded, now)
                current.add(appid)

                queued = bool(state & 8) and speed <= 0.0
                items.append({
                    "id": f"steam:{appid}",
                    "kind": "steam",
                    "appid": appid,
                    "name": name,
                    "path": str(folder),
                    "downloaded": downloaded,
                    "total": total,
                    "speed": speed,
                    "progress": (downloaded / total) if total > 0 else None,
                    "queued": queued,
                    "mtime": manifest_mtime or now,
                })

        for appid in list(self._prev):
            if appid not in current:
                self._prev.pop(appid, None)

        self._prev_active = current
        self._primed = True
        items.sort(key=lambda x: (x.get("queued", False), -x.get("speed", 0.0)))
        self.updated.emit({"items": items[:10], "root": str(self._root)})
