"""Self-check for the command bar and global hotkey (offscreen, no registration).

Hotkey registration/unregistration is always mocked: the real Win32 API is
never called, so the test leaves nothing bound in the OS.
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dynamic_island.ui import command  # noqa: E402
from dynamic_island.ui.command import CommandBar  # noqa: E402


def _flush_deletes() -> None:
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()


def _commands(runs: list[str]) -> list[dict]:
    return [
        {"id": "settings", "title": "Impostazioni", "hint": "Apri le impostazioni",
         "run": lambda: runs.append("settings")},
        {"id": "map", "title": "Mappa", "hint": "Workmap", "run": lambda: runs.append("map")},
        {"id": "shot", "title": "Screenshot", "hint": "Cattura",
         "run": lambda: runs.append("shot")},
    ]


def check_parse_hotkey() -> None:
    mods, vk = command.parse_hotkey("ctrl+alt+space")
    assert mods == command.MOD_CONTROL | command.MOD_ALT
    assert vk == 0x20, vk

    assert command.parse_hotkey("CTRL + SHIFT + f24") == (
        command.MOD_CONTROL | command.MOD_SHIFT, 0x87)
    assert command.parse_hotkey("win+a") == (command.MOD_WIN, 0x41)
    assert command.parse_hotkey("alt+9") == (command.MOD_ALT, 0x39)
    assert command.parse_hotkey("ctrl+enter") == (command.MOD_CONTROL, 0x0D)
    assert command.parse_hotkey("shift+esc") == (command.MOD_SHIFT, 0x1B)
    assert command.parse_hotkey("ctrl+alt+f1") == (
        command.MOD_CONTROL | command.MOD_ALT, 0x70)

    for invalid in ("", "ctrl", "ctrl+", "+alt+a", "ctrl+alt", "ctrl+alt+foo",
                    "ctrl+a+b", "alt+f25", "alt+space+esc", "ctrl+alt+ ",
                    "ctrl+alt+ctrl", None):
        assert command.parse_hotkey(invalid) is None, invalid
    print("parse_hotkey ok")


def check_filtering() -> None:
    runs: list[str] = []
    bar = CommandBar(_commands(runs))
    try:
        assert [c["id"] for c in bar._visible] == ["settings", "map", "shot"]
        bar.filter("imp")
        assert [c["id"] for c in bar._visible] == ["settings"]
        bar.filter("MAP")
        assert [c["id"] for c in bar._visible] == ["map"]
        bar.filter("scr")
        assert [c["id"] for c in bar._visible] == ["shot"]
        bar.filter("work")
        assert [c["id"] for c in bar._visible] == ["map"], "hint not searched"
        bar.filter("zzz")
        assert bar._visible == [] and bar.results.count() == 0
        bar.filter("")
        assert bar.results.count() == 3

        bar.set_commands([
            {"id": "a", "title": "Alfa", "run": lambda: None},
            {"id": "b", "title": "Beta", "run": lambda: None},
            {"id": "c", "title": "Gamma", "run": lambda: None},
        ])
        bar.filter("a")
        assert [c["id"] for c in bar._visible] == ["a", "b", "c"], bar._visible
    finally:
        bar.close()
        _flush_deletes()
    print("filtering ok")


def check_run_and_keys() -> None:
    runs: list[str] = []
    bar = CommandBar(_commands(runs))
    bar.open_bar()
    bar.filter("")
    bar.results.setCurrentRow(1)
    bar.run_current()
    _flush_deletes()
    assert runs == ["map"], runs

    bar = CommandBar(_commands(runs))
    bar.open_bar()
    bar.filter("shot")
    QTest.keyClick(bar.edit, Qt.Key.Key_Return)
    _flush_deletes()
    assert runs == ["map", "shot"], runs

    bar = CommandBar(_commands(runs))
    bar.open_bar()
    assert bar.results.currentRow() == 0
    QTest.keyClick(bar.edit, Qt.Key.Key_Down)
    assert bar.results.currentRow() == 1
    QTest.keyClick(bar.edit, Qt.Key.Key_Up)
    assert bar.results.currentRow() == 0
    QTest.keyClick(bar.edit, Qt.Key.Key_Escape)
    _flush_deletes()
    assert not any(widget is bar for widget in QApplication.topLevelWidgets()), \
        "Esc did not close the bar"
    print("run and keys ok")


def check_delete_on_close_and_leaks() -> None:
    app = QApplication.instance()
    before = {id(widget) for widget in app.topLevelWidgets()}
    runs: list[str] = []
    bar = CommandBar(_commands(runs))
    assert bar.testAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    bar.open_bar()
    assert bar.isVisible()
    bar.close()
    _flush_deletes()
    after = {id(widget) for widget in app.topLevelWidgets()}
    assert after <= before, after - before
    print("delete-on-close/leaks ok")


def check_set_commands_validation() -> None:
    runs: list[str] = []
    bar = CommandBar([
        {"title": "No callback"},
        "junk",
        {"id": "ok", "title": "Ok", "run": lambda: runs.append("ok")},
        {"id": "", "title": "", "run": lambda: runs.append("empty")},
    ])
    try:
        assert [c["id"] for c in bar._visible] == ["ok"], bar._visible
        bar.open_bar()
        bar.run_current()
        _flush_deletes()
        assert runs == ["ok"], runs
    finally:
        _flush_deletes()

    bar = CommandBar([])
    bar.open_bar()
    bar.run_current()
    _flush_deletes()
    assert bar._visible == []
    print("command validation ok")


def check_default_commands() -> None:
    runs: list[str] = []
    actions = {
        "settings": lambda: runs.append("settings"),
        "screenshot": lambda: runs.append("screenshot"),
        "approvals": lambda: runs.append("approvals"),
    }
    descriptors = command.default_commands(actions)
    assert [item["id"] for item in descriptors] == [
        "settings", "approvals", "screenshot"], [item["id"] for item in descriptors]
    assert all(item["title"] for item in descriptors)
    descriptors[0]["run"]()
    assert runs == ["settings"]
    assert command.default_commands() == []
    print("default commands ok")


def check_norepeat_flag() -> None:
    assert command.MOD_NOREPEAT == 0x4000
    assert command._hotkey_flags(command.MOD_CONTROL | command.MOD_ALT) == (
        command.MOD_CONTROL | command.MOD_ALT | 0x4000)

    class _Func:
        def __init__(self) -> None:
            self.argtypes = None
            self.restype = None
            self.calls: list[tuple] = []

        def __call__(self, *args):
            self.calls.append(args)
            return True

    register, unregister = _Func(), _Func()
    fake = SimpleNamespace(
        windll=SimpleNamespace(user32=SimpleNamespace(
            RegisterHotKey=register, UnregisterHotKey=unregister)),
        c_void_p=ctypes.c_void_p, c_int=ctypes.c_int,
        c_uint=ctypes.c_uint, c_bool=ctypes.c_bool,
    )
    original = (command.ctypes, command.platform.IS_WINDOWS)
    command.ctypes = fake
    command.platform.IS_WINDOWS = True
    try:
        assert command._register_hotkey(7, command.MOD_ALT, 0x41) is True
        assert register.calls[-1][2] == command.MOD_ALT | command.MOD_NOREPEAT
        command._unregister_hotkey(7)
        assert unregister.calls[-1][1] == 7
    finally:
        command.ctypes, command.platform.IS_WINDOWS = original
    print("MOD_NOREPEAT ok")


def check_hotkey_lifecycle() -> None:
    original = (command.platform.IS_WINDOWS, command._register_hotkey,
                command._unregister_hotkey)
    registered: list[int] = []
    unregistered: list[int] = []
    command.platform.IS_WINDOWS = True
    command._register_hotkey = lambda hotkey_id, mods, vk: (
        registered.append(hotkey_id) or True)
    command._unregister_hotkey = unregistered.append
    hotkey = command.GlobalHotkey({"command_hotkey": "ctrl+alt+space"})
    try:
        assert registered == [], "constructing registered the hotkey"
        assert hotkey.started is False
        assert hotkey.start() is True and hotkey.started is True
        hotkey.stop()
        assert hotkey.started is False
        assert hotkey.start() is True and hotkey.started is True
    finally:
        hotkey.stop()
        command.platform.IS_WINDOWS, command._register_hotkey, \
            command._unregister_hotkey = original
    assert len(registered) == 2 and unregistered == registered, (
        registered, unregistered)
    print("hotkey lifecycle ok")


def check_callback_exceptions_logged() -> None:
    events: list[tuple] = []

    class _Logger:
        def exception(self, *args, **kwargs):
            events.append((args, kwargs))

    original = command._LOG
    command._LOG = _Logger()

    def explode() -> None:
        raise RuntimeError("command failed")

    bar = CommandBar([{"id": "boom", "title": "Boom", "run": explode}])
    try:
        bar.open_bar()
        bar.run_current()
        _flush_deletes()
        assert len(events) == 1, events
        assert "boom" in str(events[0][0])
    finally:
        command._LOG = original
    print("callback logging ok")


def check_hotkey_failure() -> None:
    original = (command.platform.IS_WINDOWS, command._register_hotkey,
                command._unregister_hotkey)
    calls: list[tuple] = []

    def refuse(hotkey_id, mods, vk):
        calls.append((hotkey_id, mods, vk))
        return False

    command.platform.IS_WINDOWS = True
    command._register_hotkey = refuse
    command._unregister_hotkey = lambda hotkey_id: calls.append(("unreg", hotkey_id))
    try:
        hotkey = command.GlobalHotkey({"command_hotkey": "ctrl+alt+space"})
        assert hotkey.hotkey == "ctrl+alt+space"
        assert hotkey.start() is False
        assert hotkey._started is False
        assert calls and calls[-1][1:] == (
            command.MOD_CONTROL | command.MOD_ALT, 0x20), calls

        calls.clear()
        invalid = command.GlobalHotkey({"command_hotkey": "ctrl+alt+nope"})
        assert invalid.start() is False
        assert calls == [], "registered an invalid hotkey"
    finally:
        command.platform.IS_WINDOWS, command._register_hotkey, \
            command._unregister_hotkey = original
    print("hotkey failure ok")


def check_hotkey_success() -> None:
    original = (command.platform.IS_WINDOWS, command._register_hotkey,
                command._unregister_hotkey)
    registered: list[int] = []
    unregistered: list[int] = []

    def register(hotkey_id, mods, vk):
        registered.append(hotkey_id)
        return True

    command.platform.IS_WINDOWS = True
    command._register_hotkey = register
    command._unregister_hotkey = unregistered.append
    hotkey = command.GlobalHotkey({"command_hotkey": "win+shift+f12"})
    try:
        assert hotkey.start() is True
        assert hotkey._started is True and hotkey._filter_installed is True
        assert len(registered) == 1
        assert hotkey.start() is True
        assert len(registered) == 1, "start() registered twice"

        if sys.platform.startswith("win"):
            seen: list[str] = []
            hotkey.activated.connect(lambda: seen.append("hit"))
            thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
            # PostThreadMessage exercises the real Qt native-event path without
            # RegisterHotKey: WM_HOTKEY is a thread message, exactly what the
            # hotkey produces.
            assert ctypes.windll.user32.PostThreadMessageW(
                thread_id, command.WM_HOTKEY, hotkey._id + 1, 0)
            for _ in range(3):
                QApplication.processEvents()
            assert seen == [], "wrong hotkey id was accepted"
            assert ctypes.windll.user32.PostThreadMessageW(
                thread_id, command.WM_HOTKEY, hotkey._id, 0)
            for _ in range(3):
                QApplication.processEvents()
            assert seen == ["hit"], seen
    finally:
        hotkey.stop()
        hotkey.stop()
        command.platform.IS_WINDOWS, command._register_hotkey, \
            command._unregister_hotkey = original
    assert hotkey._started is False and hotkey._filter_installed is False
    assert unregistered == registered, (registered, unregistered)
    print("hotkey success ok")


def check_default_hotkey() -> None:
    assert command.GlobalHotkey({}).hotkey == "ctrl+alt+space"
    assert command.GlobalHotkey(None).hotkey == "ctrl+alt+space"
    assert command.format_hotkey("ctrl+alt+space") == "Ctrl+Alt+Space"
    assert command.format_hotkey("win+shift+f12") == "Win+Shift+F12"
    print("default hotkey ok")


def check_probe_and_reconfigure() -> None:
    original = (command.platform.IS_WINDOWS, command._register_hotkey,
                command._unregister_hotkey)
    calls: list[tuple] = []
    unregistered: list[int] = []
    command.platform.IS_WINDOWS = True
    command._register_hotkey = lambda hid, mods, vk: calls.append(
        (hid, mods, vk)) or True
    command._unregister_hotkey = unregistered.append
    hotkey = None
    try:
        assert command.probe_hotkey("ctrl+alt+space") is True
        assert unregistered == [calls[-1][0]], "probe did not release its key"
        assert command.probe_hotkey("ctrl+alt+nope") is False
        command._register_hotkey = lambda *_args: False
        assert command.probe_hotkey("ctrl+shift+f9") is False

        allowed = {command.parse_hotkey("ctrl+alt+space")}
        command._register_hotkey = lambda hid, mods, vk: (mods, vk) in allowed
        command._unregister_hotkey = lambda hid: unregistered.append(hid)
        hotkey = command.GlobalHotkey({"command_hotkey": "ctrl+alt+space"})
        assert hotkey.start() is True
        old_id = hotkey._id
        assert hotkey.reconfigure({"command_hotkey": "ctrl+shift+f9"}) is False
        assert hotkey.started is True and hotkey.hotkey == "ctrl+alt+space"
        assert hotkey._id == old_id, "failed reconfigure changed the hotkey id"
        allowed.add(command.parse_hotkey("ctrl+shift+f9"))
        assert hotkey.reconfigure({"command_hotkey": "ctrl+shift+f9"}) is True
        assert hotkey.started is True and hotkey.hotkey == "ctrl+shift+f9"
        assert unregistered[-1] == old_id, "old hotkey was not released"
        released = len(unregistered)
        assert hotkey.reconfigure(
            {"command_hotkey": "CTRL+SHIFT+F9"}) is True, "same key rejected"
        assert hotkey.hotkey == "CTRL+SHIFT+F9"
        assert len(unregistered) == released, "same key was re-registered"
    finally:
        if hotkey is not None:
            hotkey.stop()
        command.platform.IS_WINDOWS, command._register_hotkey, \
            command._unregister_hotkey = original
    print("hotkey probe/reconfigure ok")


def main() -> int:
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    check_parse_hotkey()
    check_filtering()
    check_run_and_keys()
    check_delete_on_close_and_leaks()
    check_set_commands_validation()
    check_default_commands()
    check_norepeat_flag()
    check_callback_exceptions_logged()
    check_hotkey_failure()
    check_hotkey_lifecycle()
    check_hotkey_success()
    check_default_hotkey()
    check_probe_and_reconfigure()
    print("command check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
