"""Repro probes for the B2 review findings.

Each check states the behaviour the fix must provide. The file is expected to
fail on the current branch and to pass after the B2 fixes. Offscreen only: no
network, no real clipboard secrets, no writes outside temp dirs.
"""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import urllib.error
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from dynamic_island import config, i18n, updater  # noqa: E402
from dynamic_island.providers import clipboard as clip  # noqa: E402
from dynamic_island.providers.hub import Hub  # noqa: E402
from dynamic_island.providers.timers import MAX_ACTIVE, TimersProvider  # noqa: E402
from dynamic_island.ui.clipboard import ClipboardDialog  # noqa: E402
from dynamic_island.ui.island import (MAX_CARD_H, TOP, WINDOW_H, Island)  # noqa: E402
from dynamic_island.ui.timers import TimersDialog, format_clock, timer_text  # noqa: E402

FAILS: list[str] = []

GH = ("https://github.com/Lore11-P/dynamic-island-windows/releases/"
      "download/v9.9.9/DynamicIsland-9.9.9-setup.exe")
OBJECT = "https://objects.githubusercontent.com/github-production-release-asset/x"

CFG = {"clipboard_max": 60, "clipboard_poll_ms": 100}


def check(name: str, fn) -> None:
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - a repro failure is the point
        FAILS.append(f"{name}: {type(exc).__name__}: {exc}")
    else:
        print(f"ok {name}")


def _clip(tmp: str) -> clip.ClipboardProvider:
    provider = clip.ClipboardProvider(CFG, data_dir=tmp)
    provider.is_excluded = lambda: False
    QGuiApplication.clipboard().clear()
    provider.start()
    return provider


def _texts(provider: clip.ClipboardProvider) -> list[str]:
    return [e.get("text") for e in provider.items()]


class _FakeHub:
    def __init__(self, provider=None, timers=None):
        self.clipboard_provider = provider
        self.timers_provider = timers
        self.clipboard = provider.items() if provider else []
        self.timers = timers.entries() if timers else []
        self.notified: list[dict] = []

    def copy_clipboard(self, entry_id):
        return self.clipboard_provider.copy(entry_id)

    def toggle_clipboard_pin(self, entry_id):
        return self.clipboard_provider.toggle_pin(entry_id)

    def remove_clipboard(self, entry_id):
        return self.clipboard_provider.remove(entry_id)

    def clear_clipboard(self, keep_pinned=False):
        self.clipboard_provider.clear(keep_pinned)


# ------------------------------------------------------------------ clipboard
def clipboard_exclusion_latch() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _clip(tmp)
        try:
            state = {"excluded": True}
            provider.is_excluded = lambda: state["excluded"]
            QGuiApplication.clipboard().setText("b2-secret")
            provider._capture()
            assert provider.items() == [], "privacy-excluded text stored immediately"
            state["excluded"] = False  # focus moves after the copy
            provider._capture()
            assert provider.items() == [], \
                "excluded content was stored after the exclusion ended"
            QGuiApplication.clipboard().setText("b2-public")
            provider._capture()
            assert _texts(provider) == ["b2-public"], _texts(provider)
        finally:
            provider.stop()


def clipboard_clear_repeat() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _clip(tmp)
        try:
            QGuiApplication.clipboard().setText("b2-repeat")
            provider._capture()
            provider.clear()
            assert provider.items() == []
            QGuiApplication.clipboard().setText("b2-repeat")
            provider._capture()
            assert _texts(provider) == ["b2-repeat"], \
                "same content ignored after clearing history"
        finally:
            provider.stop()


def clipboard_remove_repeat() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _clip(tmp)
        try:
            QGuiApplication.clipboard().setText("b2-remove")
            provider._capture()
            provider.remove(provider.items()[0]["id"])
            QGuiApplication.clipboard().setText("b2-remove")
            provider._capture()
            assert _texts(provider) == ["b2-remove"], \
                "same content ignored after deleting the entry"
        finally:
            provider.stop()


def clipboard_pinned_clear() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _clip(tmp)
        try:
            QGuiApplication.clipboard().setText("b2-pinned")
            provider._capture()
            provider.toggle_pin(provider.items()[0]["id"])
            QGuiApplication.clipboard().setText("b2-drop")
            provider._capture()
            dialog = ClipboardDialog(_FakeHub(provider))
            try:
                dialog._clear()
            finally:
                dialog.close()
            assert _texts(provider) == ["b2-pinned"], \
                f"Svuota deleted pinned items: {_texts(provider)}"
        finally:
            provider.stop()


def clipboard_hash_cache() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _clip(tmp)
        try:
            for index in range(4):
                image = QImage(96, 96, QImage.Format.Format_RGB32)
                image.fill(QColor(20 + index * 40, 30, 40))
                QGuiApplication.clipboard().setImage(image)
                provider._capture()
            QGuiApplication.clipboard().setText("b2-warm")
            provider._capture()
            reads: list[Path] = []
            original = Path.read_bytes

            def counted(self):
                reads.append(self)
                return original(self)

            Path.read_bytes = counted
            try:
                QGuiApplication.clipboard().setText("b2-cold")
                provider._capture()
            finally:
                Path.read_bytes = original
            assert not reads, f"re-hashed {len(reads)} stored image files on a text copy"
        finally:
            provider.stop()


def clipboard_poll_unchanged_image() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _clip(tmp)
        try:
            image = QImage(320, 240, QImage.Format.Format_RGB32)
            image.fill(QColor(50, 80, 110))
            QGuiApplication.clipboard().setImage(image)
            provider._capture()
            calls: list[int] = []
            original = clip._png_bytes

            def counted(image):
                calls.append(1)
                return original(image)

            clip._png_bytes = counted
            try:
                provider._capture()
            finally:
                clip._png_bytes = original
            assert not calls, "unchanged clipboard image re-encoded on every poll"
        finally:
            provider.stop()


def clipboard_private_storage() -> None:
    default_on = bool(config.DEFAULT_CONFIG.get("show_clipboard", True))
    roaming = "local" not in str(config.DATA_DIR).lower()
    assert not (default_on and roaming), (
        "clipboard history is enabled by default and stored under Roaming: "
        f"{config.DATA_DIR}"
    )


def clipboard_dialog_lifecycle() -> None:
    parent = QWidget()
    hub = SimpleNamespace(clipboard_provider=None, timers_provider=None,
                          clipboard=[], timers=[])
    dialogs = [ClipboardDialog(hub, parent), TimersDialog(hub, parent)]
    for dialog in dialogs:
        dialog.close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
    assert not parent.findChildren(ClipboardDialog), "closed clipboard dialog leaked"
    assert not parent.findChildren(TimersDialog), "closed timer dialog leaked"
    assert len(parent.children()) == 0, [type(c).__name__ for c in parent.children()]


# --------------------------------------------------------------------- timers
def timer_limit_ui() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = TimersProvider(data_dir=tmp)
        dialog = TimersDialog(_FakeHub(timers=provider))
        try:
            for index in range(MAX_ACTIVE):
                assert provider.start_countdown(60, f"t{index}", now=0.0)
            dialog._refresh()
            controls = dialog.preset_buttons + [
                dialog.start_button, dialog.pomodoro_button, dialog.stopwatch_button]
            assert not any(button.isEnabled() for button in controls), \
                "start controls stay enabled at the 4-timer limit"
            provider.cancel(provider.entries()[0]["id"])
            dialog._refresh()
            assert dialog.preset_buttons[0].isEnabled(), \
                "start controls not re-enabled after a timer ended"
        finally:
            dialog.close()


def pomodoro_label() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = TimersProvider(data_dir=tmp)
        dialog = TimersDialog(_FakeHub(timers=provider))
        try:
            dialog.label_edit.setText("Studio")
            dialog.pomodoro_button.click()
            entries = provider.entries()
            assert entries and entries[0]["kind"] == "pomodoro", entries
            assert entries[0]["label"] == "Studio", entries[0]["label"]
        finally:
            dialog.close()


def break_row_clock() -> None:
    text = timer_text({"kind": "pomodoro", "phase": "break",
                       "remaining_s": 200, "label": "Pomodoro"})
    assert "03:20" in text, f"break row hides the remaining clock: {text!r}"


def break_finished_title() -> None:
    i18n.set_language("it")
    hub = Hub(dict(config.DEFAULT_CONFIG), demo=True)
    seen: list[dict] = []
    hub.notify.connect(seen.append)
    hub._on_timer_finished({"kind": "pomodoro", "phase": "break", "label": "Pomodoro"})
    title = seen[-1].get("title") if seen else ""
    assert title and title != i18n.t("Pausa"), \
        f"break-end notification is titled {title!r} (ambiguous)"


def timer_overflow() -> None:
    text = format_clock(float("inf"))
    assert isinstance(text, str) and text


# -------------------------------------------------------------------- layout
def _demo_island(cfg: dict) -> tuple[Hub, Island]:
    hub = Hub(cfg, demo=True)
    island = Island(hub, cfg, demo=True)
    return hub, island


def _close_island(island: Island) -> None:
    island._timer.stop()
    island._cursor_timer.stop()
    island._outside_timer.stop()
    island.close()


def layout_overflow() -> None:
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    hub, island = _demo_island(cfg)
    try:
        hub.files = [{"path": f"C:/b2-{i}.txt", "name": f"b2-{i}.txt"}
                     for i in range(4)]
        island._calendar_rows = lambda: 6  # 6-week months are real
        blocks, height, width = island._layout()
        assert TOP + height <= WINDOW_H, (
            f"panel is clipped: top={TOP} height={height} window={WINDOW_H} "
            f"(MAX_CARD_H={MAX_CARD_H})"
        )
        assert all(rect.bottom() <= height + 0.01 for _kind, rect, *_rest in blocks)
        assert width <= 1400, width
    finally:
        _close_island(island)


def disabled_links_hidden() -> None:
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    cfg["show_clipboard"] = False
    cfg["show_timers"] = False
    hub, island = _demo_island(cfg)
    try:
        blocks, _height, _width = island._layout()
        kinds = {block[0] for block in blocks}
        assert "clip_link" not in kinds, "clipboard link shown while disabled"
        assert "timer_link" not in kinds, "timer link shown while disabled"
    finally:
        _close_island(island)


def demo_guard() -> None:
    hub = Hub(dict(config.DEFAULT_CONFIG), demo=True)
    assert hub.clipboard_provider is None, "demo mode created a clipboard provider"
    assert hub.timers_provider is None, "demo mode created a timers provider"


# ------------------------------------------------------------------- updater
class _Response:
    def __init__(self, payload: bytes, headers=None, url: str = ""):
        self._payload = payload
        self._pos = 0
        self.headers = headers or {}
        self._url = url

    def read(self, size: int = -1) -> bytes:
        end = len(self._payload) if size is None or size < 0 else self._pos + size
        chunk = self._payload[self._pos:end]
        self._pos += len(chunk)
        return chunk

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _serve(response: _Response, seen: list[str] | None = None):
    def fake(url, timeout):
        if seen is not None:
            seen.append(url)
        return response
    return fake


def updater_host_policy() -> None:
    payload = b"PE"
    original = updater._urlopen
    updater._urlopen = _serve(_Response(
        payload, {"Content-Length": "2", "Content-Type": "application/octet-stream"}))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            urls = ("http://github.com/Lore11-P/dynamic-island-windows/"
                    "releases/download/v9/x-setup.exe",
                    "https://evil.test/x-setup.exe")
            paths = [updater.download(
                {"asset_url": url, "asset_name": "x-setup.exe", "size": 2}, tmp)
                for url in urls]
            assert paths == [None, None], f"untrusted URLs accepted: {paths}"
    finally:
        updater._urlopen = original


def updater_truncated() -> None:
    payload = b"PE"
    digest = "sha256:" + hashlib.sha256(payload).hexdigest()
    original = updater._urlopen
    updater._urlopen = _serve(_Response(
        payload, {"Content-Length": "100", "Content-Type": "application/octet-stream"},
        OBJECT))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = updater.download(
                {"asset_url": GH, "asset_name": "x-setup.exe", "size": 100,
                 "asset_digest": digest}, tmp)
            assert path is None, f"truncated installer accepted: {path}"
    finally:
        updater._urlopen = original


def updater_digest() -> None:
    payload = b"PE"
    wrong = "sha256:" + hashlib.sha256(b"other").hexdigest()
    original = updater._urlopen
    updater._urlopen = _serve(_Response(
        payload, {"Content-Length": "2", "Content-Type": "application/octet-stream"},
        OBJECT))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = updater.download(
                {"asset_url": GH, "asset_name": "x-setup.exe", "size": 2,
                 "asset_digest": wrong}, tmp)
            assert path is None, f"installer accepted with a wrong sha256: {path}"
    finally:
        updater._urlopen = original


def updater_valid_download() -> None:
    payload = b"PE-installer"
    digest = "sha256:" + hashlib.sha256(payload).hexdigest()
    original = updater._urlopen
    updater._urlopen = _serve(_Response(
        payload, {"Content-Length": str(len(payload)),
                  "Content-Type": "application/octet-stream"}, OBJECT))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = updater.download(
                {"asset_url": GH, "asset_name": "x-setup.exe", "size": len(payload),
                 "asset_digest": digest}, tmp)
            assert path is not None, "valid HTTPS GitHub installer was refused"
            assert path.read_bytes() == payload
    finally:
        updater._urlopen = original


def updater_digest_exposed() -> None:
    digest = "sha256:" + "a" * 64
    original = updater._api_json
    updater._api_json = lambda url: {
        "tag_name": "v9.9.9", "html_url": GH, "body": "",
        "assets": [{"name": "x-setup.exe", "browser_download_url": GH,
                    "size": 2, "digest": digest}],
    }
    try:
        release = updater.latest_release()
        assert release is not None
        assert release["assets"][0].get("digest") == digest, \
            "GitHub asset digest dropped from the release payload"
    finally:
        updater._api_json = original


def updater_http_errors() -> None:
    original = updater._api_json

    def raise_code(code):
        def fake(url):
            raise urllib.error.HTTPError(url, code, "error", None, None)
        return fake

    def offline(url):
        raise urllib.error.URLError("offline")

    try:
        signatures = []
        for fake in (raise_code(404), raise_code(403), offline):
            updater._api_json = fake
            info = updater.check("1.0.0")
            signatures.append((info.get("error"), info.get("status"),
                               info.get("code"), info.get("message")))
        assert len(set(signatures)) == 3, \
            f"404, 403 and offline are indistinguishable: {signatures}"
    finally:
        updater._api_json = original


def updater_filename() -> None:
    name = updater._safe_name("D" * 140 + "-setup.exe")
    assert name.lower().endswith(".exe"), f"installer extension lost: {name!r}"
    assert len(name) <= 120, len(name)


def updater_prerelease() -> None:
    assert updater.is_newer("1.0.0-rc2", "1.0.0-rc3"), "rc3 not newer than rc2"
    assert updater.is_newer("1.0.0-rc1", "1.0.0"), "stable not newer than rc1"
    assert not updater.is_newer("1.0.0", "1.0.0-rc1"), "rc1 offered over stable"


def main() -> int:
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    checks = (
        ("clipboard exclusion latch", clipboard_exclusion_latch),
        ("clipboard clear repeat", clipboard_clear_repeat),
        ("clipboard remove repeat", clipboard_remove_repeat),
        ("clipboard pinned clear", clipboard_pinned_clear),
        ("clipboard image hash cache", clipboard_hash_cache),
        ("clipboard unchanged image poll", clipboard_poll_unchanged_image),
        ("clipboard private storage", clipboard_private_storage),
        ("clipboard/timer dialog lifecycle", clipboard_dialog_lifecycle),
        ("timer limit UI", timer_limit_ui),
        ("pomodoro label", pomodoro_label),
        ("pomodoro break clock", break_row_clock),
        ("pomodoro break title", break_finished_title),
        ("timer overflow", timer_overflow),
        ("layout overflow", layout_overflow),
        ("disabled links hidden", disabled_links_hidden),
        ("demo guard", demo_guard),
        ("updater host policy", updater_host_policy),
        ("updater truncated body", updater_truncated),
        ("updater sha256", updater_digest),
        ("updater valid download", updater_valid_download),
        ("updater digest exposed", updater_digest_exposed),
        ("updater 404/403/offline", updater_http_errors),
        ("updater filename", updater_filename),
        ("updater prerelease", updater_prerelease),
    )
    for name, fn in checks:
        check(name, fn)
    if FAILS:
        print(f"\n{len(FAILS)} B2 repro failure(s):")
        for failure in FAILS:
            print(f" - {failure}")
        return 1
    print("\nb2 repro ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
