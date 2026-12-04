"""Command bar and the Windows global hotkey that opens it.

The bar lists plain-text commands injected by the app (id, title, hint, run);
Enter runs the selected one. The hotkey is thread-local Win32 RegisterHotKey
captured through QAbstractNativeEventFilter; on other platforms start() is a
quiet no-op returning False.
"""
from __future__ import annotations

import ctypes
import itertools
import logging
from typing import Callable

from PySide6.QtCore import (QAbstractNativeEventFilter, QCoreApplication, QEvent,
                            QObject, Qt, Signal)
from PySide6.QtWidgets import QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from .. import platform
from ..i18n import t
from .dialogs import Dialog

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

_LOG = logging.getLogger(__name__)

_MODIFIERS = {
    "ctrl": MOD_CONTROL, "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN, "windows": MOD_WIN,
}
_KEYS = {"space": 0x20, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B}
_HOTKEY_IDS = itertools.count(0xB500)

DEFAULT_COMMANDS = (
    ("settings", "Impostazioni", "Apri le impostazioni"),
    ("map", "Mappa", "Workmap e sessioni"),
    ("clipboard", "Appunti", "Cronologia appunti"),
    ("timers", "Timer", "Timer, Pomodoro e cronometro"),
    ("notifications", "Notifiche", "Cronologia notifiche"),
    ("approvals", "Approvazioni", "Richieste di approvazione"),
    ("screenshot", "Screenshot", "Cattura lo schermo"),
    ("record", "Registra schermo", "Avvia o ferma la registrazione"),
    ("phone", "Telefono", "Trasferisci file dal telefono"),
    ("recordwall", "Record Wall", "Muro dei dischi Navidrome"),
)


def _virtual_key(token: str) -> int | None:
    if len(token) == 1 and token.isascii() and token.isalnum():
        return ord(token.upper())
    if token.startswith("f") and token[1:].isdigit():
        number = int(token[1:])
        if 1 <= number <= 24:
            return 0x70 + number - 1
        return None
    return _KEYS.get(token)


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """Parse "ctrl+alt+space" into Windows (modifiers, virtual-key), or None.

    At least one modifier is required so a bare key is never grabbed globally.
    """
    if not isinstance(text, str):
        return None
    parts = [part.strip().lower() for part in text.split("+")]
    if not parts or any(not part for part in parts):
        return None
    mods = 0
    vk = None
    for part in parts:
        if part in _MODIFIERS:
            mods |= _MODIFIERS[part]
            continue
        code = _virtual_key(part)
        if code is None or vk is not None:
            return None
        vk = code
    if vk is None or mods == 0:
        return None
    return mods, vk


def format_hotkey(text: str) -> str:
    """Render a stored shortcut as a menu label: ctrl+alt+space -> Ctrl+Alt+Space."""
    names = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift",
             "win": "Win", "windows": "Win"}
    parts = [part.strip() for part in str(text or "").split("+") if part.strip()]
    out: list[str] = []
    for part in parts:
        low = part.lower()
        if low in names:
            out.append(names[low])
        elif len(low) == 1:
            out.append(low.upper())
        elif low.startswith("f") and low[1:].isdigit():
            out.append("F" + low[1:])
        else:
            out.append(part[:1].upper() + part[1:])
    return "+".join(out)


def default_commands(actions: dict[str, Callable[[], None]] | None = None) -> list[dict]:
    """Descriptors for the tray/app commands whose callback was injected."""
    actions = actions or {}
    result: list[dict] = []
    for key, title, hint in DEFAULT_COMMANDS:
        run = actions.get(key)
        if callable(run):
            result.append({"id": key, "title": t(title), "hint": t(hint), "run": run})
    return result


def _match_score(command: dict, needle: str) -> int | None:
    if not needle:
        return 0
    title = command["title"].lower()
    hint = command["hint"].lower()
    if title.startswith(needle):
        return 0
    if needle in title:
        return 1
    if needle in hint:
        return 2
    # Fuzzy: all typed characters appear in order in the title.
    position = 0
    for char in needle:
        position = title.find(char, position)
        if position < 0:
            return None
        position += 1
    return 3


class CommandBar(Dialog):
    """Small modal palette: type to filter, Enter to run, Esc to close."""

    def __init__(self, commands: list[dict] | None = None,
                 parent: QWidget | None = None):
        super().__init__(t("Comandi"), parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMinimumWidth(520)
        self.resize(580, 420)
        self._commands: list[dict] = []
        self._visible: list[dict] = []

        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText(t("Digita un comando\u2026"))
        self.edit.installEventFilter(self)
        self.results = QListWidget(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(self.edit)
        layout.addWidget(self.results, 1)

        self.edit.textChanged.connect(self.filter)
        self.edit.returnPressed.connect(self.run_current)
        self.results.itemActivated.connect(lambda _item: self.run_current())
        self.set_commands(commands or [])

    # ------------------------------------------------------------- public API
    def set_commands(self, commands: list[dict] | None) -> None:
        self._commands = []
        for command in commands or []:
            if not isinstance(command, dict):
                continue
            run = command.get("run")
            if not callable(run):
                continue
            title = str(command.get("title") or command.get("id") or "").strip()
            if not title:
                continue
            self._commands.append({
                "id": str(command.get("id") or title),
                "title": title,
                "hint": str(command.get("hint") or ""),
                "run": run,
            })
        self.filter(self.edit.text())

    def open_bar(self) -> None:
        self.edit.clear()
        self.filter("")
        self.show()
        self.raise_()
        self.activateWindow()
        self.edit.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def filter(self, text: str) -> None:
        needle = (text or "").strip().lower()
        scored = []
        for index, command in enumerate(self._commands):
            score = _match_score(command, needle)
            if score is not None:
                scored.append((score, index, command))
        scored.sort(key=lambda row: (row[0], row[1]))
        self._visible = [row[2] for row in scored]

        self.results.clear()
        for command in self._visible:
            item = QListWidgetItem(command["title"])
            item.setData(Qt.ItemDataRole.UserRole, command["id"])
            if command["hint"]:
                item.setToolTip(command["hint"])
            self.results.addItem(item)
        if self._visible:
            self.results.setCurrentRow(0)

    def run_current(self) -> None:
        row = self.results.currentRow()
        if not 0 <= row < len(self._visible):
            row = 0
        if not self._visible:
            return
        run = self._visible[row]["run"]
        self.close()
        try:
            run()
        except Exception:
            _LOG.exception("command %r failed", self._visible[row]["id"])

    # ------------------------------------------------------------- internals
    def _step(self, delta: int) -> None:
        count = self.results.count()
        if not count:
            return
        self.results.setCurrentRow((self.results.currentRow() + delta) % count)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.edit and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                self._step(1)
                return True
            if key == Qt.Key.Key_Up:
                self._step(-1)
                return True
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
        return super().eventFilter(watched, event)


# ------------------------------------------------------------------ hotkey
def _hotkey_flags(mods: int) -> int:
    """Modifiers plus MOD_NOREPEAT: holding the keys must not spam activations."""
    return int(mods) | MOD_NOREPEAT


def _register_hotkey(hotkey_id: int, mods: int, vk: int) -> bool:
    if not platform.IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        user32.RegisterHotKey.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
        user32.RegisterHotKey.restype = ctypes.c_bool
        return bool(user32.RegisterHotKey(None, hotkey_id, _hotkey_flags(mods), vk))
    except Exception:
        return False


def _unregister_hotkey(hotkey_id: int) -> None:
    if not platform.IS_WINDOWS:
        return
    try:
        user32 = ctypes.windll.user32
        user32.UnregisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.UnregisterHotKey.restype = ctypes.c_bool
        user32.UnregisterHotKey(None, hotkey_id)
    except Exception:
        pass


def probe_hotkey(text: str) -> bool:
    """Try the real registration once (then release) to detect OS conflicts."""
    parsed = parse_hotkey(text)
    if parsed is None:
        return False
    if not platform.IS_WINDOWS:
        return True
    mods, vk = parsed
    hotkey_id = next(_HOTKEY_IDS)
    if not _register_hotkey(hotkey_id, mods, vk):
        return False
    _unregister_hotkey(hotkey_id)
    return True


class GlobalHotkey(QObject, QAbstractNativeEventFilter):
    """Application-wide hotkey from cfg["command_hotkey"] (default ctrl+alt+space)."""

    activated = Signal()

    def __init__(self, cfg: dict | None = None, parent: QObject | None = None):
        QObject.__init__(self, parent)
        QAbstractNativeEventFilter.__init__(self)
        self._hotkey = str((cfg or {}).get("command_hotkey") or "ctrl+alt+space")
        self._id = next(_HOTKEY_IDS)
        self._started = False
        self._filter_installed = False

    @property
    def hotkey(self) -> str:
        return self._hotkey

    @property
    def started(self) -> bool:
        return self._started

    def start(self) -> bool:
        if self._started:
            return True
        if not platform.IS_WINDOWS:
            return False
        parsed = parse_hotkey(self._hotkey)
        if parsed is None:
            _LOG.warning("invalid command hotkey: %r", self._hotkey)
            return False
        app = QCoreApplication.instance()
        if app is None:
            return False
        mods, vk = parsed
        if not _register_hotkey(self._id, mods, vk):
            _LOG.warning("RegisterHotKey failed for %r", self._hotkey)
            return False
        try:
            app.installNativeEventFilter(self)
        except Exception:
            _unregister_hotkey(self._id)
            return False
        self._filter_installed = True
        self._started = True
        return True

    def reconfigure(self, cfg: dict | None = None) -> bool:
        """Register the new key before releasing the old one; roll back on failure."""
        text = str((cfg or {}).get("command_hotkey") or "ctrl+alt+space").strip()
        if self._started and text == self._hotkey:
            return True
        parsed = parse_hotkey(text)
        if parsed is None or not platform.IS_WINDOWS:
            return False
        if self._started and parsed == parse_hotkey(self._hotkey):
            self._hotkey = text  # same key, different spelling: no re-register
            return True
        if not self._started:
            self._hotkey = text
            return self.start()
        new_id = next(_HOTKEY_IDS)
        mods, vk = parsed
        if not _register_hotkey(new_id, mods, vk):
            return False
        old_id = self._id
        self._id = new_id
        self._hotkey = text
        _unregister_hotkey(old_id)
        return True

    def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        if self._filter_installed:
            try:
                app = QCoreApplication.instance()
                if app is not None:
                    app.removeNativeEventFilter(self)
            except Exception:
                pass
            self._filter_installed = False
        _unregister_hotkey(self._id)

    def nativeEventFilter(self, event_type, message) -> bool:
        if not self._started:
            return False
        try:
            if bytes(event_type) != b"windows_generic_MSG":
                return False
            import ctypes.wintypes
            msg = ctypes.wintypes.MSG.from_address(int(message))
        except Exception:
            return False
        if msg.message == WM_HOTKEY and int(msg.wParam) == self._id:
            self.activated.emit()
            return True
        return False
