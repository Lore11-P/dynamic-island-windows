"""Clipboard history in the GUI thread, with Windows privacy exclusions.

Text, images and local files are recorded; nothing is written to logs.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QMimeData, QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QGuiApplication, QImage

from .. import platform

MAX_TEXT = 10000
PASSWORD_MANAGERS = (
    "keepass", "1password", "bitwarden", "lastpass", "dashlane",
    "enpass", "protonpass", "keeper", "nordpass",
)
_EXCLUDE_FORMAT = "ExcludeClipboardContentFromMonitorProcessing"
_VIEWER_FORMAT = "Clipboard Viewer Ignore"
_HISTORY_FORMAT = "CanIncludeInClipboardHistory"
_WIN_READY = False


def _win_api():
    """Configure Win32 prototypes once; default int restypes truncate handles."""
    global _WIN_READY
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    if not _WIN_READY:
        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_bool
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.c_bool
        user32.RegisterClipboardFormatW.argtypes = [ctypes.c_wchar_p]
        user32.RegisterClipboardFormatW.restype = ctypes.c_uint
        user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
        user32.IsClipboardFormatAvailable.restype = ctypes.c_bool
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        user32.GetClipboardData.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_bool
        _WIN_READY = True
    return user32, kernel32


def is_password_manager(name: str) -> bool:
    """True for the process names of common password managers."""
    base = os.path.basename(str(name or "")).lower()
    return any(token in base for token in PASSWORD_MANAGERS)


def _foreground_exe() -> str:
    if not platform.IS_WINDOWS:
        return ""
    try:
        user32, kernel32 = _win_api()
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        user32.GetWindowThreadProcessId.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_ulong)]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        handle = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(len(buf))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass
    return ""


def format_excluded(user32=None, kernel32=None) -> bool | None:
    """Read the Windows clipboard exclusion formats, leaving it closed again.

    True means a privacy marker, False means none, None means the clipboard is
    busy/unreadable: the caller must retry later without latching anything.
    """
    if not platform.IS_WINDOWS:
        return False
    try:
        if user32 is None:
            api, k32 = _win_api()
        else:
            api, k32 = user32, kernel32 or _win_api()[1]
        if not api.OpenClipboard(None):
            return None  # another app holds it: skip this poll
        try:
            for name in (_EXCLUDE_FORMAT, _VIEWER_FORMAT):
                fmt = api.RegisterClipboardFormatW(name)
                if fmt and api.IsClipboardFormatAvailable(fmt):
                    return True
            fmt = api.RegisterClipboardFormatW(_HISTORY_FORMAT)
            if fmt and api.IsClipboardFormatAvailable(fmt):
                handle = api.GetClipboardData(fmt)
                if handle:
                    ptr = k32.GlobalLock(handle)
                    if ptr:
                        try:
                            value = ctypes.cast(
                                ptr, ctypes.POINTER(ctypes.c_uint32)).contents.value
                        finally:
                            k32.GlobalUnlock(handle)
                        if value == 0:
                            return True
        finally:
            api.CloseClipboard()
    except Exception:
        return None
    return False


def _clipboard_sequence() -> int | None:
    """Windows clipboard sequence number; None when it cannot help (offscreen)."""
    if not platform.IS_WINDOWS:
        return None
    try:
        if QGuiApplication.platformName() in ("offscreen", "minimal"):
            return None
        user32 = ctypes.windll.user32
        user32.GetClipboardSequenceNumber.restype = ctypes.c_uint
        return int(user32.GetClipboardSequenceNumber())
    except Exception:
        return None


def _png_bytes(image: QImage) -> bytes | None:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buf, "PNG"):
        return None
    return bytes(buf.data())


class ClipboardProvider(QObject):
    """Clipboard history for the current session, persisted as JSON metadata."""

    updated = Signal(object)

    def __init__(self, cfg: dict, data_dir=None):
        super().__init__()
        self._cfg = cfg
        self._dir = (Path(data_dir) if data_dir is not None
                     else platform.local_data_dir())
        self._json = self._dir / "clipboard.json"
        self._images = self._dir / "clipboard"
        self._items: list[dict] = []
        self._last: tuple | None = None
        self._revision = 0
        self._last_rev: int | None = None
        self._last_seq: int | None = None
        self._excluded_seq: int | None = None
        self._excluded_signature: tuple | None = None
        self._prime = False
        self._capturing = False
        self._running = False
        self._connected = False
        self._log = lambda *a: None
        self._timer = QTimer(self)
        try:
            interval = max(100, int(cfg.get("clipboard_poll_ms", 800)))
        except (TypeError, ValueError):
            interval = 800
        self._timer.setInterval(interval)
        self._timer.timeout.connect(self._capture)
        self._load()

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._running:
            return
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            try:
                clipboard.dataChanged.connect(self._on_clipboard_changed)
                self._connected = True
            except Exception:
                pass
        self._running = True
        self._timer.start()
        self._prime = True
        self._capture()

    def stop(self) -> None:
        self._running = False
        self._timer.stop()
        if not self._connected:
            return
        self._connected = False
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            try:
                clipboard.dataChanged.disconnect(self._on_clipboard_changed)
            except Exception:
                pass

    # --------------------------------------------------------------- reading
    def items(self) -> list[dict]:
        return [self._copy_entry(e) for e in self._items]

    def search(self, query: str) -> list[dict]:
        needle = (query or "").strip().lower()
        if not needle:
            return self.items()
        found: list[dict] = []
        for entry in self._items:
            parts = [entry.get("text") or "", entry.get("kind") or ""]
            parts.extend(os.path.basename(str(p)) for p in entry.get("files") or [])
            if needle in " ".join(parts).lower():
                found.append(self._copy_entry(entry))
        return found

    def is_excluded(self) -> bool | None:
        """True for privacy markers/password managers, None when unknown."""
        try:
            if platform.IS_LINUX:
                clipboard = QGuiApplication.clipboard()
                mime = clipboard.mimeData() if clipboard is not None else None
                if mime is not None and mime.hasFormat("x-kde-passwordManagerHint"):
                    return True
            marker = format_excluded()
            if marker is None:
                return None
            return marker or is_password_manager(_foreground_exe())
        except Exception:
            return None

    def _on_clipboard_changed(self) -> None:
        self._revision += 1
        self._capture()

    def _capture(self) -> None:
        if self._capturing:
            return
        self._capturing = True
        try:
            revision = self._revision
            sequence = _clipboard_sequence()
            if (not self._prime and self._connected
                    and revision == self._last_rev
                    and (sequence is None or sequence == self._last_seq)):
                return
            self._last_rev = revision
            self._last_seq = sequence
            excluded = self.is_excluded()
            if excluded is None:
                self._last_rev = None  # busy clipboard: retry on the next poll
                return
            if excluded:
                self._prime = False
                if sequence is not None:
                    # Latch the sequence number without reading the secret.
                    self._excluded_seq = sequence
                    self._excluded_signature = None
                    self._last = ("seq", sequence)
                else:
                    candidate = self._candidate()
                    self._excluded_signature = (
                        self._signature(candidate) if candidate else None)
                    self._last = self._excluded_signature
                return
            if self._excluded_seq is not None:
                if sequence is None or sequence == self._excluded_seq:
                    return
                self._excluded_seq = None
            candidate = self._candidate()
            signature = self._signature(candidate) if candidate else None
            if self._excluded_signature is not None:
                if signature == self._excluded_signature:
                    return
                self._excluded_signature = None
            if self._prime:
                self._prime = False
                self._last = signature
                return
            if signature is None or signature == self._last:
                return
            self._last = signature
            self._store(candidate, signature)
        except Exception as exc:
            self._log(f"clipboard capture failed: {exc}")
        finally:
            self._capturing = False

    def _candidate(self) -> dict | None:
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            return None
        mime = clipboard.mimeData()
        if mime is None:
            return None
        if mime.hasUrls():
            files = [os.path.normpath(u.toLocalFile()) for u in mime.urls()
                     if u.isLocalFile() and u.toLocalFile()]
            if files:
                return {"kind": "files", "files": files[:100]}
        if mime.hasImage():
            image = clipboard.image()
            if not image.isNull():
                data = _png_bytes(image)
                if data:
                    return {"kind": "image", "data": data,
                            "sha1": hashlib.sha1(data).hexdigest()}
        if mime.hasText():
            text = mime.text()
            if text and text.strip() and len(text) <= MAX_TEXT:
                return {"kind": "text", "text": text}
        return None

    # ------------------------------------------------------------- mutations
    def copy(self, entry_id: str) -> bool:
        entry = self._find(entry_id)
        if entry is None:
            return False
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            return False
        previous = self._last
        self._last = self._signature_of(entry)
        try:
            kind = entry.get("kind")
            if kind == "text":
                clipboard.setText(entry.get("text") or "")
            elif kind == "image":
                image = QImage(str(entry.get("path") or ""))
                if image.isNull():
                    self._last = previous
                    return False
                clipboard.setImage(image)
            elif kind == "files":
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(p))
                              for p in entry.get("files") or []])
                clipboard.setMimeData(mime)
            else:
                self._last = previous
                return False
        except Exception as exc:
            self._last = previous
            self._log(f"clipboard copy failed: {exc}")
            return False
        return True

    def toggle_pin(self, entry_id: str) -> bool:
        entry = self._find(entry_id)
        if entry is None:
            return False
        entry["pinned"] = not bool(entry.get("pinned"))
        self._save()
        self._emit()
        return True

    def remove(self, entry_id: str) -> bool:
        entry = self._find(entry_id)
        if entry is None:
            return False
        self._items.remove(entry)
        self._delete_image(entry)
        self._last = None
        self._save()
        self._emit()
        return True

    def clear(self, keep_pinned: bool = False) -> None:
        if keep_pinned:
            removed = [e for e in self._items if not e.get("pinned")]
            self._items = [e for e in self._items if e.get("pinned")]
        else:
            removed = list(self._items)
            self._items = []
        for entry in removed:
            self._delete_image(entry)
        self._last = None
        self._save()
        self._emit()

    # --------------------------------------------------------------- storage
    def _store(self, candidate: dict, signature: tuple) -> None:
        now = time.time()
        existing = next(
            (e for e in self._items if self._signature_of(e) == signature), None)
        if existing is not None:
            if self._items and self._items[0] is existing:
                return
            self._items.remove(existing)
            existing["at"] = now
            self._items.insert(0, existing)
            self._save()
            self._emit()
            return

        entry = {
            "id": uuid.uuid4().hex,
            "kind": candidate["kind"],
            "text": candidate.get("text") or "",
            "path": "",
            "files": list(candidate.get("files") or []),
            "pinned": False,
            "at": now,
            "sha1": candidate.get("sha1") or "",
        }
        if entry["kind"] == "image":
            if not self._write_image(entry, candidate["data"]):
                return
        self._items.insert(0, entry)
        self._trim()
        self._save()
        self._emit()

    def _write_image(self, entry: dict, data: bytes) -> bool:
        try:
            self._images.mkdir(parents=True, exist_ok=True)
            path = self._images / f"{entry['id']}.png"
            path.write_bytes(data)
            entry["path"] = str(path)
            return True
        except Exception as exc:
            self._log(f"clipboard image save failed: {exc}")
            return False

    def _delete_image(self, entry: dict) -> None:
        if entry.get("kind") != "image":
            return
        try:
            path = Path(str(entry.get("path") or "")).resolve()
            if path.parent == self._images.resolve() and path.is_file():
                path.unlink()
        except Exception:
            pass

    def _trim(self) -> None:
        try:
            limit = max(1, int(self._cfg.get("clipboard_max", 60)))
        except (TypeError, ValueError):
            limit = 60
        while len(self._items) > limit:
            for index in range(len(self._items) - 1, -1, -1):
                item = self._items[index]
                if not item.get("pinned"):
                    self._delete_image(item)
                    del self._items[index]
                    break
            else:
                break  # everything pinned: keep them

    def _load(self) -> None:
        try:
            raw = json.loads(self._json.read_text(encoding="utf-8-sig"))
        except Exception:
            return
        if not isinstance(raw, list):
            return
        seen: set[tuple] = set()
        seen_ids: set[str] = set()
        loaded: list[dict] = []
        dirty = False
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind")
            if kind not in ("text", "image", "files"):
                continue
            try:
                at = float(item.get("at") or 0.0)
            except (TypeError, ValueError):
                at = 0.0
            files = item.get("files")
            entry = {
                "id": str(item.get("id") or uuid.uuid4().hex),
                "kind": kind,
                "text": str(item.get("text") or ""),
                "path": str(item.get("path") or ""),
                "files": [str(p) for p in files if isinstance(p, str)]
                if isinstance(files, list) else [],
                "pinned": bool(item.get("pinned")),
                "at": at,
                "sha1": str(item.get("sha1") or ""),
            }
            if entry["id"] in seen_ids:
                entry["id"] = uuid.uuid4().hex
            if kind == "image":
                try:
                    if not entry["path"] or not Path(entry["path"]).is_file():
                        continue
                except (OSError, ValueError):
                    continue
                if not entry["sha1"]:
                    try:
                        entry["sha1"] = hashlib.sha1(
                            Path(entry["path"]).read_bytes()).hexdigest()
                        dirty = True
                    except OSError:
                        continue
            elif kind == "files":
                if not entry["files"]:
                    continue
            elif not entry["text"].strip():
                continue
            signature = self._signature_of(entry)
            if signature in seen:
                continue
            seen.add(signature)
            seen_ids.add(entry["id"])
            loaded.append(entry)
        self._items = loaded
        self._trim()
        self._sweep_orphans()
        if dirty:
            self._save()

    def _sweep_orphans(self) -> None:
        """Delete PNGs no loaded entry points at (crashes leave them behind)."""
        try:
            if not self._images.is_dir():
                return
            used = {Path(str(e.get("path") or "")).resolve()
                    for e in self._items if e.get("kind") == "image"}
            for path in self._images.glob("*.png"):
                try:
                    if path.resolve() not in used:
                        path.unlink()
                except OSError:
                    continue
        except OSError:
            pass

    def _save(self) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            tmp = self._json.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._items, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._json)
        except Exception as exc:
            self._log(f"clipboard save failed: {exc}")

    # --------------------------------------------------------------- helpers
    def _emit(self) -> None:
        self.updated.emit(self.items())

    def _find(self, entry_id: str) -> dict | None:
        return next((e for e in self._items if e.get("id") == entry_id), None)

    @staticmethod
    def _copy_entry(entry: dict) -> dict:
        return {**entry, "files": list(entry.get("files") or [])}

    @staticmethod
    def _signature(candidate: dict) -> tuple:
        kind = candidate.get("kind")
        if kind == "text":
            return ("text", candidate.get("text") or "")
        if kind == "files":
            return ("files", tuple(candidate.get("files") or []))
        if kind == "image":
            value = candidate.get("sha1")
            if not value:
                value = hashlib.sha1(candidate.get("data") or b"").hexdigest()
            return ("image", value)
        return ("unknown",)

    def _signature_of(self, entry: dict) -> tuple:
        kind = entry.get("kind")
        if kind == "text":
            return ("text", entry.get("text") or "")
        if kind == "files":
            return ("files", tuple(entry.get("files") or []))
        if kind == "image":
            return ("image", entry.get("sha1") or entry.get("path") or "")
        return ("unknown",)
