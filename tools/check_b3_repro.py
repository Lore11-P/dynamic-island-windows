"""B3 bug-tester repro: lyrics race, volume HUD, notifications, battery.

Every check is an assertion that fails on the current B3 code and passes once
the reported defect is fixed.  No network, no audio, no real wpndatabase and
no writes under the real %APPDATA%.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import time
import traceback
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = Path(tempfile.mkdtemp(prefix="b3_repro_"))
# config.DATA_DIR and FileShelf must not touch the live profile.
os.environ["APPDATA"] = str(_TMP)
os.environ["XDG_CONFIG_HOME"] = str(_TMP)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QFont, QImage, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from dynamic_island import config, i18n, shelf as _shelf, theme  # noqa: E402
from dynamic_island.providers.hub import Hub  # noqa: E402
from dynamic_island.providers.lyrics import LyricsProvider  # noqa: E402
from dynamic_island.providers.notifications import (  # noqa: E402
    FILETIME_EPOCH, NotificationsProvider, _friendly_app,
)
from dynamic_island.providers.volume import VolumeProvider  # noqa: E402
from dynamic_island.ui.island import Island  # noqa: E402
from dynamic_island.ui.notifications import NotificationsDialog  # noqa: E402

_shelf.prepare_temp_shelf = lambda: None

CFG = dict(config.DEFAULT_CONFIG)


def _hub() -> Hub:
    return Hub(dict(CFG), demo=True)


def _island(hub: Hub) -> Island:
    return Island(hub, hub.cfg, demo=True)


def _close_island(island: Island) -> None:
    island._timer.stop()
    island._cursor_timer.stop()
    island._outside_timer.stop()
    island.close()


def _toast(title: str, body: str = "") -> bytes:
    texts = f'<text id="1">{title}</text>'
    if body:
        texts += f'<text id="2">{body}</text>'
    return (f'<toast><visual><binding template="ToastText02">{texts}'
            "</binding></visual></toast>").encode("utf-8")


def _filetime(epoch: float) -> int:
    return int((epoch + FILETIME_EPOCH) * 10_000_000)


def _make_db(path: Path, rows: list[tuple[int, float, bytes]]) -> None:
    connection = sqlite3.connect(path)
    connection.executescript(
        "create table Notification (Id integer, ArrivalTime integer, "
        "Payload blob, HandlerId integer);"
        "create table NotificationHandler (RecordId integer, PrimaryId text);"
    )
    connection.execute(
        "insert into NotificationHandler values (1, ?)",
        ("Microsoft.WindowsStore_8wekyb3d8bbwe!App",))
    for notification_id, arrival, payload in rows:
        connection.execute(
            "insert into Notification values (?, ?, ?, 1)",
            (notification_id, _filetime(arrival), payload))
    connection.commit()
    connection.close()


def _notification(hub: Hub, notification_id: int, title: str,
                  body: str = "", at: float = 1.0) -> dict:
    item = {
        "id": notification_id, "app": "Teams", "title": title, "body": body,
        "at": at, "aumid": "",
    }
    hub._on_notifications({
        "items": [item] + list(hub.notifications),
        "latest_id": notification_id,
        "count": len(hub.notifications) + 1,
    })
    return item


def check_stale_lyrics_payload_is_ignored() -> None:
    hub = _hub()
    provider = LyricsProvider({}, Path(tempfile.mkdtemp(dir=_TMP)))
    provider.updated.connect(hub._on_lyrics)
    provider.set_track("Track A", "Artist A", 200)
    provider._publish(("Track A", "Artist A", 200), [(0.0, "line A")],
                      provider._seq)
    stale = provider.payload()
    assert stale["title"] == "Track A"

    # The user switches to B after A's payload was built but before delivery.
    hub.media = {"title": "Track B", "artist": "Artist B",
                 "durationSec": 200.0, "positionSec": 0.0}
    hub._lyrics_track = ("Track B", "Artist B", 200.0)
    provider.set_track("Track B", "Artist B", 200)
    assert hub.lyrics is None or hub.lyrics.get("title") == "Track B"
    hub._on_lyrics(stale)
    assert hub.lyrics is None or hub.lyrics.get("title") == "Track B", (
        f"stale lyrics accepted after track switch: {hub.lyrics!r}")
    assert hub.lyrics_line() == "", (
        f"island would show A's line under B: {hub.lyrics_line()!r}")


def check_volume_hud_trailing_edge_and_mute() -> None:
    hub = _hub()
    seen: list[dict] = []
    hub.notify.connect(seen.append)
    hub._on_volume({"level": 40, "muted": False, "at": 1.0})  # prime
    hub._volume_hud_at = time.monotonic()  # HUD just shown
    hub._on_volume({"level": 41, "muted": False, "at": 2.0})
    hub._on_volume({"level": 42, "muted": False, "at": 3.0})
    QTest.qWait(700)  # trailing edge must fire after the 0.5 s window
    volume = [p for p in seen if p.get("kind") == "volume"]
    assert volume, "rapid volume changes produced no HUD at all"
    assert volume[-1]["subtitle"].startswith("42%"), (
        f"final volume lost by leading-edge throttle: {volume[-1]!r}")

    muted_hub = _hub()
    muted_seen: list[dict] = []
    muted_hub.notify.connect(muted_seen.append)
    muted_hub._on_volume({"level": 40, "muted": False, "at": 4.0})
    muted_hub._volume_hud_at = time.monotonic()
    muted_hub._on_volume({"level": 40, "muted": True, "at": 5.0})
    QTest.qWait(100)
    muted = [p for p in muted_seen if p.get("kind") == "volume"]
    assert muted and muted[-1]["muted"] is True, (
        "mute inside the throttle window was never shown")


def check_notification_recovery_does_not_retoast_old_row() -> None:
    hub = _hub()
    seen: list[dict] = []
    hub.notify.connect(seen.append)
    n11 = {"id": 11, "app": "Teams", "title": "New", "body": "b11",
           "at": 11.0, "aumid": ""}
    n10 = {"id": 10, "app": "Teams", "title": "Old", "body": "b10",
           "at": 10.0, "aumid": ""}
    hub._on_notifications({"items": [n11, n10], "latest_id": 11})
    hub._on_notifications({"items": [], "latest_id": None})  # read error
    hub._on_notifications({"items": [n10], "latest_id": 10})  # recovery
    toasts = [p for p in seen if p.get("kind") == "notification"]
    assert not toasts, f"old notification re-toasted after recovery: {toasts!r}"

    # A latest-id decrease is also an old row, not an arrival.
    decrease = _hub()
    decrease_seen: list[dict] = []
    decrease.notify.connect(decrease_seen.append)
    decrease._on_notifications({"items": [n11, n10], "latest_id": 11})
    decrease._on_notifications({"items": [n10], "latest_id": 10})
    toasts = [p for p in decrease_seen if p.get("kind") == "notification"]
    assert not toasts, f"latest-id decrease re-toasted old row: {toasts!r}"

    # The first non-empty read is the baseline, even if startup read was empty.
    first = _hub()
    first_seen: list[dict] = []
    first.notify.connect(first_seen.append)
    first._on_notifications({"items": [], "latest_id": None})
    first._on_notifications({"items": [n10], "latest_id": 10})
    toasts = [p for p in first_seen if p.get("kind") == "notification"]
    assert not toasts, f"first real DB read toasted old history: {toasts!r}"


def check_notification_toast_keeps_body() -> None:
    hub = _hub()
    seen: list[dict] = []
    hub.notify.connect(seen.append)
    hub._on_notifications({"items": [{"id": 10, "app": "Chat",
                                      "title": "old", "body": "",
                                      "at": 1.0, "aumid": ""}],
                           "latest_id": 10})
    hub._on_notifications({"items": [{"id": 12, "app": "Chat",
                                      "title": "Mario", "body": "Ciao a tutti",
                                      "at": 2.0, "aumid": ""}],
                           "latest_id": 12})
    toast = [p for p in seen if p.get("kind") == "notification"][-1]
    subtitle = toast["subtitle"]
    assert "Mario" in subtitle and "Ciao a tutti" in subtitle, (
        f"toast dropped the message body: {subtitle!r}")


def check_notification_db_error_keeps_history() -> None:
    with tempfile.TemporaryDirectory(dir=_TMP) as tmp:
        db = Path(tmp) / "wpndatabase.db"
        _make_db(db, [(11, 1_700_000_002, _toast("New", "body")),
                      (10, 1_700_000_001, _toast("Old"))])
        provider = NotificationsProvider({}, db)
        seen: list[dict] = []
        provider.updated.connect(seen.append)
        provider._poll()
        assert [i["id"] for i in provider.payload()["items"]] == [11, 10]

        db.write_bytes(b"not a sqlite database")
        provider._poll()
        assert provider.payload()["items"], "DB read failure wiped history"
        assert len(seen) == 1, "DB read failure emitted an empty snapshot"


def check_notification_db_uri_is_escaped() -> None:
    # Windows usernames/folders may contain '#'; the URI must be escaped.
    with tempfile.TemporaryDirectory(prefix="b3#folder_", dir=_TMP) as tmp:
        db = Path(tmp) / "wpndatabase.db"
        _make_db(db, [(2, 1_700_000_002, _toast("Two")),
                      (1, 1_700_000_001, _toast("One"))])
        provider = NotificationsProvider({}, db)
        assert len(provider._read()) == 2, (
            "unescaped '#' in the sqlite file: URI lost the database")


def check_notification_placeholders_do_not_starve_rows() -> None:
    # Empty toast placeholders must not consume the query row budget.
    with tempfile.TemporaryDirectory(dir=_TMP) as tmp:
        db = Path(tmp) / "wpndatabase.db"
        rows = [(100 + i, 1_700_000_100 - i, b"\x00" * 18) for i in range(30)]
        rows += [(i, 1_700_000_000 + i, _toast(f"valid {i}"))
                 for i in range(1, 4)]
        _make_db(db, rows)
        provider = NotificationsProvider({"notification_rows": 30}, db)
        items = provider._read()
        assert len(items) == 3, (
            f"placeholders starved notification_rows: got {len(items)}")


class _FlakyEndpoint:
    def __init__(self) -> None:
        self.calls = 0
        self.poller = 0

    def GetMasterVolumeLevelScalar(self) -> float:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("endpoint disappeared")
        return 0.34

    def GetMute(self) -> bool:
        return False


def check_volume_endpoint_recovers() -> None:
    endpoint = _FlakyEndpoint()
    with patch("dynamic_island.providers.volume._open_endpoint",
               return_value=endpoint):
        provider = VolumeProvider({"volume_poll_ms": 100})
        seen: list[dict] = []
        provider.updated.connect(seen.append)
        provider.start()
        try:
            QTest.qWait(3500)
        finally:
            provider.stop()
    assert provider.available is True, (
        "one COM failure disabled volume polling permanently")
    assert seen and seen[-1]["level"] == 34, (
        f"volume HUD did not recover after endpoint retry: {seen!r}")


def check_volume_hud_keeps_open_panel() -> None:
    hub = _hub()
    island = _island(hub)
    try:
        island._expanded = True
        island._pinned = True
        island._hover = True
        island.show_notification({"kind": "volume", "title": "Volume",
                                  "subtitle": "42%", "progress": 0.42,
                                  "accent": theme.ACCENT, "muted": False})
        assert island._expanded is True, "volume HUD collapsed an expanded panel"
        assert island._pinned is True, "volume HUD unpinned a pinned panel"
        assert island._hover is True, "volume HUD dropped panel hover state"
    finally:
        _close_island(island)


def check_battery_uses_charging_not_plugged() -> None:
    hub = _hub()
    island = _island(hub)
    texts: list[str] = []
    island._text = lambda _p, _r, text, *a, **k: texts.append(str(text))
    try:
        image = QImage(200, 22, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        island._paint_sys_battery(
            painter, QRectF(0, 0, 200, 22),
            {"percent": 100, "plugged": True, "charging": False})
        painter.end()
        assert i18n.t("in carica") not in texts, (
            "100% plugged shows 'in carica' even though not charging")
        texts.clear()
        painter = QPainter(image)
        island._paint_sys_battery(
            painter, QRectF(0, 0, 200, 22),
            {"percent": 80, "plugged": True, "charging": True})
        painter.end()
        assert i18n.t("in carica") in texts, "charging battery lost its label"
    finally:
        _close_island(island)


def check_volume_card_has_one_bar() -> None:
    hub = _hub()
    island = _island(hub)
    try:
        island._notification = {
            "kind": "volume", "title": "Volume", "subtitle": "42%",
            "progress": 0.42, "accent": theme.ACCENT, "muted": False,
        }
        island._notif_start = time.monotonic() - 0.6
        island._notif_dur = 3.0
        image = QImage(352, 60, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        island._paint_notification(painter, QRectF(0, 0, 352, 60))
        painter.end()
        level_bar = image.pixelColor(176, 51).alpha() > 0
        countdown = image.pixelColor(176, 55).alpha() > 0
        assert not (level_bar and countdown), (
            "volume card draws level bar and countdown bar stacked")
    finally:
        _close_island(island)


class _FakeNotificationProvider:
    def open_app(self, item: dict) -> bool:
        return bool(item.get("aumid"))

    def can_open(self, item: dict) -> bool:
        return bool(item.get("aumid"))


def check_open_app_is_per_item() -> None:
    hub = _hub()
    valid = {"id": 2, "app": "Store", "title": "ok", "body": "",
             "at": 2.0, "aumid": "Microsoft.WindowsStore_8wekyb3d8bbwe!App"}
    invalid = {"id": 1, "app": "Pdf", "title": "no", "body": "",
               "at": 1.0, "aumid": ""}
    hub.notifications = [valid, invalid]
    hub.notifications_provider = _FakeNotificationProvider()
    dialog = NotificationsDialog(hub)
    try:
        rows = {
            dialog.list.item(i).data(Qt.ItemDataRole.UserRole): i
            for i in range(dialog.list.count())
        }
        dialog.list.setCurrentRow(rows[1])
        dialog._update_buttons()
        assert not dialog.open_button.isEnabled(), (
            "Apri app enabled for a notification without a valid AUMID")
        dialog.list.setCurrentRow(rows[2])
        dialog._update_buttons()
        assert dialog.open_button.isEnabled(), (
            "Apri app disabled for a valid AUMID")
    finally:
        dialog.close()


def check_notification_labels_describe_local_hide() -> None:
    hub = _hub()
    first = NotificationsDialog(hub)
    try:
        before = first.list.count()
        first.list.setCurrentRow(0)
        first._remove()
        assert first.list.count() == before - 1
    finally:
        first.close()
    second = NotificationsDialog(hub)
    try:
        after = second.list.count()
        labels = (second.remove_button.text(), second.clear_button.text())
        note = " ".join(label.text() for label in second.findChildren(QLabel))
        persisted = after < before
        renamed = ("Rimuovi" not in labels and "Svuota" not in labels
                   and ("vista" in note.lower() or "finestra" in note.lower()))
        assert persisted or renamed, (
            f"local-only hide looks destructive and is lost on reopen: "
            f"labels={labels!r}, rows {before}->{after}")
    finally:
        second.close()


def check_duration_key_is_normalized() -> None:
    hub = _hub()
    hub._media_state = {"active": {
        "title": "Same", "artist": "Artist", "durationSec": 200.0,
        "positionSec": 0.0,
    }}
    hub._rebuild()
    hub.lyrics = {"lines": [[0.0, "kept"]]}
    hub._media_state["active"]["durationSec"] = 200.4  # same rounded second
    hub._rebuild()
    assert hub.lyrics is not None, (
        "float duration noise cleared lyrics until the next track")
    assert hub.lyrics_line() == "kept", hub.lyrics_line()


def check_friendly_notification_app_name() -> None:
    assert _friendly_app(r"C:\Program Files\Foo\FooBar.exe") == "FooBar", (
        f"exe suffix leaked as app name: {_friendly_app(r'C:\\Tools\\FooBar.exe')!r}")
    name = _friendly_app("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify")
    assert name in ("Spotify", "Spotify Music"), (
        f"unfriendly package name shown to the user: {name!r}")


def check_budgeted_notification_labels_are_accessible() -> None:
    app = QApplication.instance()
    previous = app.font()
    dialog = None
    try:
        app.setFont(QFont("Segoe UI", 18))  # text scaling, not app scaling
        hub = _hub()
        dialog = NotificationsDialog(hub)
        item = dialog.list.item(0)
        row = dialog.list.itemWidget(item)
        tooltip = any(label.toolTip() for label in row.findChildren(QLabel))
        assert item.sizeHint().height() >= row.sizeHint().height() or tooltip, (
            f"history row clips at large fonts: row={row.sizeHint().height()} "
            f"item={item.sizeHint().height()}, no tooltip")
    finally:
        if dialog is not None:
            dialog.close()
        app.setFont(previous)


def check_config_documents_poll_keys() -> None:
    missing = [key for key in ("power_poll_ms", "notifications_poll_ms")
               if key not in config.DEFAULT_CONFIG]
    assert not missing, f"poll keys read by providers but absent from config: {missing}"


CHECKS = (
    check_stale_lyrics_payload_is_ignored,
    check_volume_hud_trailing_edge_and_mute,
    check_notification_recovery_does_not_retoast_old_row,
    check_notification_toast_keeps_body,
    check_notification_db_error_keeps_history,
    check_notification_db_uri_is_escaped,
    check_notification_placeholders_do_not_starve_rows,
    check_volume_endpoint_recovers,
    check_volume_hud_keeps_open_panel,
    check_battery_uses_charging_not_plugged,
    check_volume_card_has_one_bar,
    check_open_app_is_per_item,
    check_notification_labels_describe_local_hide,
    check_duration_key_is_normalized,
    check_friendly_notification_app_name,
    check_budgeted_notification_labels_are_accessible,
    check_config_documents_poll_keys,
)


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841
    i18n.set_language("it")
    theme.apply("notte")
    failures = 0
    try:
        for check in CHECKS:
            try:
                check()
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"FAIL {check.__name__}: {exc}")
                traceback.print_exc(limit=2)
            else:
                print(f"PASS {check.__name__}")
    finally:
        i18n.set_language("it")
        theme.apply("notte")
    if failures:
        print(f"b3 repro: {failures} failure(s)")
        return 1
    print("b3 repro ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
