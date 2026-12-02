"""Self-check for the B3 UI: lyrics, battery, volume HUD and notifications."""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Keep FileShelf's boot marker out of the real %APPDATA% during the check.
_CHECK_DATA = Path(tempfile.gettempdir()) / "dynamic_island_b3_check"
_CHECK_DATA.mkdir(parents=True, exist_ok=True)
os.environ["APPDATA"] = str(_CHECK_DATA)
os.environ["XDG_CONFIG_HOME"] = str(_CHECK_DATA)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dynamic_island import config, i18n, icons, theme  # noqa: E402
from dynamic_island import shelf as _shelf  # noqa: E402
from dynamic_island.providers.hub import Hub  # noqa: E402
from dynamic_island.ui.island import MAX_CARD_H, TOP, WINDOW_H, Island  # noqa: E402
from dynamic_island.ui.notifications import NotificationsDialog  # noqa: E402

# The demo Hub builds a FileShelf; keep this check away from the live shelf
# temp dir and from writing a boot marker.
_shelf.prepare_temp_shelf = lambda: None

CFG = dict(config.DEFAULT_CONFIG)


def _demo_island() -> tuple[Hub, Island]:
    cfg = dict(CFG)
    hub = Hub(cfg, demo=True)
    island = Island(hub, cfg, demo=True)
    return hub, island


def _close_island(island: Island) -> None:
    island._timer.stop()
    island._cursor_timer.stop()
    island._outside_timer.stop()
    island.close()


def check_demo_state() -> None:
    hub = Hub(dict(CFG), demo=True)
    assert hub.battery and hub.battery["percent"] == 72
    assert hub.battery["plugged"] is False
    assert hub.volume and hub.volume["level"] == 42
    assert hub.lyrics and hub.lyrics["lines"]
    assert len(hub.notifications) >= 1
    assert hub.notifications_latest == hub.notifications[0]["id"]
    assert hub.lyrics_line(), "demo shows no lyric line at the demo position"
    assert hub.notifications_count() == len(hub.notifications)
    assert hub.lyrics_provider is None and hub.power_provider is None
    assert hub.volume_provider is None and hub.notifications_provider is None
    print("demo state ok")


def check_lyrics_line() -> None:
    hub = Hub(dict(CFG), demo=True)
    hub.media["positionSec"] = 0.0
    hub.lyrics = {"lines": [(0.0, "zero"), (10.0, "ten")]}
    assert hub.lyrics_line() == "zero"
    hub.media["positionSec"] = 9.9
    assert hub.lyrics_line() == "zero"
    hub.media["positionSec"] = 10.0
    assert hub.lyrics_line() == "ten"
    hub.media["positionSec"] = 99.0
    assert hub.lyrics_line() == "ten"
    hub.lyrics = None
    assert hub.lyrics_line() == ""
    hub.lyrics = {"lines": []}
    assert hub.lyrics_line() == ""
    print("lyrics lookup ok")


def check_battery_layout() -> None:
    hub, island = _demo_island()
    try:
        hub.battery = {"percent": 72, "plugged": False, "charging": False}
        kinds = {block[0] for block in island._layout()[0]}
        assert "sys_battery" in kinds, kinds
        hub.battery = None
        kinds = {block[0] for block in island._layout()[0]}
        assert "sys_battery" not in kinds, "battery row shown without battery"
        hub.battery = {"percent": 72, "plugged": True, "charging": True}
        kinds = {block[0] for block in island._layout()[0]}
        assert "sys_battery" in kinds
    finally:
        _close_island(island)
    print("battery row ok")


def check_layout() -> None:
    hub, island = _demo_island()
    try:
        hub.files = [
            {"path": f"C:/b3-{i}.txt", "name": f"b3-{i}.txt", "exists": True,
             "is_dir": False, "ext": "TXT", "size": 1024}
            for i in range(4)
        ]
        island._calendar_rows = lambda: 6  # real 6-week months
        blocks, height, width = island._layout()
        assert height <= MAX_CARD_H, (height, MAX_CARD_H)
        assert TOP + height <= WINDOW_H, (TOP, height, WINDOW_H)
        assert all(rect.bottom() <= height + 0.01 for _kind, rect, *_rest in blocks)
        assert width <= 1400, width
        kinds = {block[0] for block in blocks}
        assert {"sys_battery", "file_rows", "weather", "calendar"} <= kinds, kinds
    finally:
        _close_island(island)
    print("expanded layout fits ok")


def _render(island: Island, theme_name: str) -> None:
    theme.apply(theme_name)
    island._snap_geometry()
    island.fade.snap(1.0)
    island.expand.snap(1.0)
    island.icons.snap(0.0)
    island._prev_mode = None
    image = QImage(island.width(), island.height(), QImage.Format.Format_ARGB32)
    image.fill(0)
    island.render(image)
    assert not image.isNull()


def check_render() -> None:
    hub, island = _demo_island()
    try:
        hub.media["positionSec"] = 83.0
        hub.battery = {"percent": 72, "plugged": False, "charging": False}
        hub.files = [
            {"path": f"C:/b3-{i}.txt", "name": f"b3-{i}.txt", "exists": True,
             "is_dir": False, "ext": "TXT", "size": 1024}
            for i in range(4)
        ]
        island._calendar_rows = lambda: 6
        island._expanded = True
        for name in ("notte", "chiaro"):
            _render(island, name)
        hub.lyrics = None
        _render(island, "notte")
        assert hub.lyrics_line() == ""
    finally:
        _close_island(island)
        theme.apply("notte")
    print("media/lyrics/battery render ok")


def check_volume_hud() -> None:
    hub = Hub(dict(CFG), demo=True)
    seen: list[dict] = []
    hub.notify.connect(seen.append)
    hub._on_volume({"level": 42, "muted": False, "at": 1.0})
    assert seen == [], f"first payload must only prime: {seen}"
    hub._on_volume({"level": 43, "muted": False, "at": 2.0})
    assert seen and seen[-1]["kind"] == "volume", seen
    assert abs(float(seen[-1]["progress"]) - 0.43) < 1e-6
    assert seen[-1]["subtitle"] == "43%", seen[-1]

    hub._volume_hud_at = 0.0  # bypass the drag throttle for the mute case
    hub._on_volume({"level": 43, "muted": True, "at": 3.0})
    assert seen[-1]["muted"] is True
    assert i18n.t("muto") in seen[-1]["subtitle"], seen[-1]

    hub._volume_hud_at = time.monotonic()
    count = len(seen)
    hub._on_volume({"level": 44, "muted": True, "at": 4.0})
    assert len(seen) == count, "volume HUD not throttled"
    QTest.qWait(650)
    assert len(seen) == count + 1, "trailing HUD value was lost"
    assert seen[-1]["subtitle"].startswith("44%"), seen[-1]
    print("volume HUD signal ok")


def check_notification_signal() -> None:
    hub = Hub(dict(CFG), demo=True)
    seen: list[dict] = []
    hub.notify.connect(seen.append)
    first = {"id": 10, "app": "Firefox", "title": "Download completato",
             "body": "setup.exe", "at": 1.0, "aumid": ""}
    hub._on_notifications({"items": [first], "latest_id": 10, "count": 1})
    assert seen == [], f"first payload must only prime: {seen}"
    assert hub.notifications_count() == 1

    second = {"id": 11, "app": "Teams", "title": "Nuovo messaggio",
              "body": "Ciao", "at": 2.0, "aumid": ""}
    hub._on_notifications({"items": [second, first], "latest_id": 11, "count": 2})
    assert seen and seen[-1]["kind"] == "notification", seen
    assert seen[-1]["title"] == "Teams", seen[-1]
    assert seen[-1]["subtitle"] == "Nuovo messaggio \u00b7 Ciao", seen[-1]

    body = {"id": 12, "app": "App", "title": "", "body": "x" * 300, "at": 3.0,
            "aumid": ""}
    hub._on_notifications({"items": [body, second, first], "latest_id": 12, "count": 3})
    assert seen[-1]["subtitle"] == "x" * 120, len(seen[-1]["subtitle"])
    assert "x" * 121 not in seen[-1]["subtitle"]
    print("notification signal ok")


def check_dialog() -> None:
    hub = Hub(dict(CFG), demo=True)
    dialog = NotificationsDialog(hub)
    try:
        assert dialog.testAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        assert dialog.windowTitle() == i18n.t("Notifiche")
        assert dialog.list.count() == len(hub.notifications), dialog.list.count()
        assert dialog.open_button.text() == i18n.t("Apri app")
        assert dialog.remove_button.text() == i18n.t("Nascondi")
        assert dialog.clear_button.text() == i18n.t("Nascondi tutte")
        assert not dialog.empty.isVisibleTo(dialog)
        assert dialog.open_button.isEnabled() is False  # demo has no provider

        class _Provider:
            def can_open(self, item):
                return bool(item.get("aumid"))

            def open_app(self, item):
                return True

        hub.notifications[0]["aumid"] = "Microsoft.WindowsStore_8wekyb3d8bbwe!App"
        calls: list[dict] = []
        hub.notifications_provider = _Provider()
        hub.open_notification = lambda item: calls.append(item) or True
        dialog._update_buttons()
        assert dialog.open_button.isEnabled()
        dialog.list.setCurrentRow(0)
        dialog._open_app()
        assert calls and calls[0]["id"] == hub.notifications[0]["id"], calls

        before = len(hub.notifications)
        dialog.list.setCurrentRow(0)
        dialog._remove()
        assert dialog.list.count() == before - 1, dialog.list.count()

        newest = {"id": 99, "app": "Store", "title": "Aggiorna", "body": "",
                  "at": time.time(), "aumid": ""}
        hub.notifications = [newest] + hub.notifications
        hub.changed.emit()
        assert dialog.list.count() == before - 1 + 1, dialog.list.count()

        hub.notifications_provider = None
        dialog._clear()
        assert dialog.list.count() == 0
        assert dialog.empty.isVisibleTo(dialog)
        assert not dialog.clear_button.isEnabled()
        assert len(hub.notifications) == before + 1, "Svuota changed the hub list"
        dialog._open_app()  # no selection, no crash
    finally:
        dialog.close()
    print("notifications dialog ok")


def check_volume_paint() -> None:
    hub, island = _demo_island()
    try:
        start = time.monotonic()
        for muted in (False, True):
            payload = {
                "kind": "volume", "title": "Volume", "subtitle": "42%",
                "progress": 0.42, "accent": theme.ACCENT, "muted": muted,
            }
            image = QImage(352, 60, QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            island._notification = payload
            island._notif_start = start - 0.6
            island._notif_dur = 3.0
            island._paint_notification(painter, QRectF(0, 0, 352, 60))
            painter.end()
            assert any(image.pixelColor(x, 51).alpha() > 0 for x in range(20, 330)), \
                "volume progress bar did not paint"
            assert image.pixelColor(176, 55).alpha() == 0, \
                "volume card still paints a second countdown bar"

        image = QImage(64, 64, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        icons.volume(painter, QRectF(8, 8, 48, 48), theme.ACCENT, 1.5, muted=False)
        icons.volume(painter, QRectF(8, 8, 48, 48), theme.ACCENT, 1.5, muted=True)
        icons.bell(painter, QRectF(8, 8, 48, 48), theme.ACCENT, 1.5)
        painter.end()
    finally:
        _close_island(island)
    print("volume/notification paint ok")


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841
    i18n.set_language("it")
    theme.apply("notte")
    try:
        check_demo_state()
        check_lyrics_line()
        check_battery_layout()
        check_layout()
        check_render()
        check_volume_hud()
        check_notification_signal()
        check_dialog()
        check_volume_paint()
    finally:
        i18n.set_language("it")
        theme.apply("notte")
    print("b3 ui check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
