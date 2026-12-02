"""GitHub release check and installer download. Standard library only.

The repo may have no releases yet: 404, rate limits and offline errors are
reported separately so the app can show an honest message. Nothing here runs an
installer, and an asset is downloaded only over HTTPS from GitHub hosts with a
verified sha256 digest.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .version import REPO, __version__

API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
HEADERS = {
    "User-Agent": f"DynamicIsland/{__version__}",
    "Accept": "application/vnd.github+json",
}
CHUNK = 256 * 1024
MAX_BYTES = 500 * 1024 * 1024
READ_TIMEOUT = 30
TOTAL_TIMEOUT = 120
ALLOWED_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})

# Keeps queued bridges alive until their slot runs; Qt drops events of dead objects.
_PENDING: set = set()
_BACKOFF_UNTIL = 0.0


def _api_json(url: str) -> dict:
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def _parse_release(data) -> dict | None:
    if not isinstance(data, dict):
        return None
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return None
    assets = []
    for item in data.get("assets") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        url = str(item.get("browser_download_url") or "")
        if not name or not url:
            continue
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        assets.append({
            "name": name,
            "url": url,
            "size": size,
            "digest": str(item.get("digest") or ""),
        })
    return {
        "version": re.sub(r"^[vV]", "", tag),
        "tag": tag,
        "url": str(data.get("html_url") or RELEASES_URL),
        "notes": str(data.get("body") or ""),
        "assets": assets,
    }


def _load_release() -> dict | None:
    return _parse_release(_api_json(API_URL))


def latest_release() -> dict | None:
    try:
        return _load_release()
    except Exception:
        return None


def _pre_key(value: str) -> tuple:
    """Order rc2 < rc3 < stable and dotted identifiers like semver."""
    identifiers = []
    for part in str(value or "").strip().split("."):
        chunks = re.findall(r"\d+|[A-Za-z]+", part)
        key = tuple((0, int(c)) if c.isdigit() else (1, c.lower()) for c in chunks)
        identifiers.append(key or ((1, part.lower()),))
    return tuple(identifiers)


def _version_key(value: str) -> tuple:
    """Numeric tuple, stable flag, then prerelease key (build metadata ignored)."""
    text = re.sub(r"^[vV]", "", str(value or "").strip())
    text = text.split("+", 1)[0]
    core, sep, pre = text.partition("-")
    parts = []
    for part in core.split("."):
        match = re.match(r"\d+", part)
        parts.append(int(match.group()) if match else 0)
    while len(parts) < 4:
        parts.append(0)
    return (tuple(parts), 0 if sep else 1, _pre_key(pre) if sep else ())


def is_newer(current: str, latest: str) -> bool:
    return _version_key(latest) > _version_key(current)


def _pick_asset(assets: list) -> dict | None:
    best = None
    best_key = None
    for asset in assets or []:
        name = str(asset.get("name") or "").lower()
        if not (name.endswith(".exe") or name.endswith(".msi")):
            continue
        if "setup" not in name and "install" not in name:
            continue
        key = (2 if name.endswith(".exe") else 1,
               1 if "setup" in name else 0)
        if best_key is None or key > best_key:
            best, best_key = asset, key
    return best


def _error(code: str, status: int | None, message: str) -> dict:
    return {
        "available": False,
        "version": "",
        "url": RELEASES_URL,
        "asset_url": None,
        "asset_name": "",
        "asset_digest": "",
        "asset_size": 0,
        "notes": "",
        "error": code,
        "status": status,
        "code": code,
        "message": message,
    }


def check(current: str = __version__, use_backoff: bool = False) -> dict:
    global _BACKOFF_UNTIL
    result = {
        "available": False,
        "version": "",
        "url": RELEASES_URL,
        "asset_url": None,
        "asset_name": "",
        "asset_digest": "",
        "asset_size": 0,
        "notes": "",
        "error": None,
        "status": None,
        "code": None,
        "message": "",
    }
    if use_backoff and time.monotonic() < _BACKOFF_UNTIL:
        return _error("rate_limited", 403, "rate limited")
    try:
        release = _load_release()
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        if status == 404:
            return _error("not_found", status, "no release")
        if status in (403, 429):
            _BACKOFF_UNTIL = time.monotonic() + 30 * 60
            return _error("rate_limited", status, "rate limited")
        return _error("http", status, f"HTTP {status}")
    except (urllib.error.URLError, TimeoutError, OSError):
        return _error("offline", None, "offline")
    except Exception:
        return _error("invalid", None, "invalid response")
    if release is None:
        return _error("invalid", None, "invalid response")
    _BACKOFF_UNTIL = 0.0
    result["version"] = release["version"]
    result["url"] = release["url"]
    result["notes"] = release["notes"]
    asset = _pick_asset(release["assets"])
    if asset is not None and _trusted_url(asset["url"]):
        result["asset_url"] = asset["url"]
        result["asset_name"] = asset["name"]
        valid = _sha256_digest(asset.get("digest"))
        result["asset_digest"] = f"sha256:{valid}" if valid else ""
        result["asset_size"] = int(asset.get("size") or 0)
    result["available"] = is_newer(current, release["version"])
    return result


def _safe_name(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "")).strip("._")
    suffix = Path(clean).suffix
    if suffix.lower() not in (".exe", ".msi"):
        return clean[:120] or "DynamicIsland-update.exe"
    stem = clean[:-len(suffix)].rstrip("._-")
    stem = stem[:max(1, 120 - len(suffix))].rstrip("._-")
    return (stem or "DynamicIsland-update") + suffix


def _trusted_url(url: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        return False
    if parts.scheme.lower() != "https":
        return False
    if parts.username is not None or parts.password is not None:
        return False
    try:
        if parts.port is not None and parts.port != 443:
            return False
    except ValueError:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    return host in ALLOWED_HOSTS


def _urlopen(url: str, timeout: int):
    request = urllib.request.Request(url, headers=HEADERS)
    return urllib.request.urlopen(request, timeout=timeout)


def _content_length(response) -> int | None:
    try:
        value = response.headers.get("Content-Length")
        return int(value) if value is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def _content_type_ok(response) -> bool:
    try:
        value = response.headers.get("Content-Type") or ""
    except AttributeError:
        return True
    kind = str(value).split(";", 1)[0].strip().lower()
    if not kind:
        return True
    return not (kind.startswith("text/") or kind in ("application/json",
                                                     "application/xml"))


def _sha256_digest(value) -> str | None:
    match = re.fullmatch(r"sha256:([0-9a-fA-F]{64})", str(value or "").strip())
    return match.group(1).lower() if match else None


def mark_of_the_web(path: Path) -> None:
    """Tag a downloaded installer so Windows shows the SmartScreen prompt."""
    if not sys.platform.startswith("win"):
        return
    try:
        with open(f"{path}:Zone.Identifier", "w", encoding="utf-8",
                  newline="") as handle:
            handle.write("[ZoneTransfer]\r\nZoneId=3\r\n")
    except OSError:
        pass


def download(info: dict, dest_dir) -> Path | None:
    """Save a verified installer in a unique temp dir; never run it."""
    info = info or {}
    url = str(info.get("asset_url") or "")
    if not url or not _trusted_url(url):
        return None
    digest = _sha256_digest(info.get("asset_digest") or info.get("digest"))
    if digest is None:
        return None
    try:
        expected = int(info.get("size") or info.get("asset_size") or 0)
    except (TypeError, ValueError):
        return None
    if expected <= 0 or expected > MAX_BYTES:
        return None
    name = info.get("asset_name") or url.rsplit("/", 1)[-1]
    safe = _safe_name(str(name))
    if Path(safe).suffix.lower() not in (".exe", ".msi"):
        return None

    work = None
    part = None
    try:
        root = Path(dest_dir)
        root.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="DynamicIsland-update-", dir=str(root)))
        target = work / safe
        part = target.with_name(target.name + ".part")
        deadline = time.monotonic() + TOTAL_TIMEOUT
        hasher = hashlib.sha256()
        total = 0
        with _urlopen(url, READ_TIMEOUT) as response:
            final = str(getattr(response, "geturl", lambda: "")() or "")
            if final and not _trusted_url(final):
                raise ValueError("untrusted redirect")
            if not _content_type_ok(response):
                raise ValueError("unexpected content type")
            length = _content_length(response)
            if length is not None and length != expected:
                raise ValueError("size mismatch")
            with open(part, "wb") as handle:
                while True:
                    if time.monotonic() > deadline:
                        raise TimeoutError("download deadline exceeded")
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > expected or total > MAX_BYTES:
                        raise ValueError("update larger than expected")
                    hasher.update(chunk)
                    handle.write(chunk)
        if total != expected:
            raise ValueError("truncated body")
        if hasher.hexdigest() != digest:
            raise ValueError("sha256 mismatch")
        part.replace(target)
        mark_of_the_web(target)
        return target
    except Exception:
        if part is not None:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)
        return None


def _run_async(work, callback) -> None:
    """Run work() off the GUI thread and deliver the result on the GUI thread."""
    bridge = None
    try:
        from PySide6.QtCore import QObject, Signal, Slot
        from PySide6.QtWidgets import QApplication

        if QApplication.instance() is not None:
            class _Bridge(QObject):
                done = Signal()

                def __init__(self) -> None:
                    super().__init__()
                    self.value = None
                    self.callback = None

                @Slot()
                def deliver(self) -> None:
                    _PENDING.discard(self)
                    callback = self.callback
                    self.callback = None
                    if callback is not None:
                        callback(self.value)

            # The bridge lives in the GUI thread, so deliver() is queued there.
            bridge = _Bridge()
            bridge.callback = callback
            bridge.done.connect(bridge.deliver)
            _PENDING.add(bridge)
    except Exception:
        bridge = None

    def worker() -> None:
        try:
            value = work()
        except Exception:
            value = None
        if bridge is not None:
            bridge.value = value
            bridge.done.emit()
            return
        try:
            callback(value)
        except Exception:
            pass

    threading.Thread(target=worker, daemon=True).start()


def check_async(callback, use_backoff: bool = False) -> None:
    _run_async(lambda: check(__version__, use_backoff=use_backoff), callback)


def download_async(info: dict, dest_dir, callback) -> None:
    _run_async(lambda: download(info, dest_dir), callback)
