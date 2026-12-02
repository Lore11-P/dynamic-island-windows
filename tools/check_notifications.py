"""Self-check for NotificationsProvider against a synthetic wpndatabase."""
from __future__ import annotations

import codecs
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.providers.notifications import (  # noqa: E402
    FILETIME_EPOCH, NotificationsProvider, _filetime_to_epoch, _friendly_app,
    _valid_aumid,
)


def filetime(epoch: float) -> int:
    return int((epoch + FILETIME_EPOCH) * 10_000_000)


def toast(title: str, body: str = "") -> bytes:
    texts = f'<text id="1">{title}</text>'
    if body:
        texts += f'<text id="2">{body}</text>'
    return (f'<toast><visual><binding template="ToastText02">{texts}'
            "</binding></visual></toast>").encode("utf-8")


def make_db(path: Path) -> None:
    base = 1_700_000_000
    connection = sqlite3.connect(path)
    connection.executescript(
        "create table Notification (Id integer, ArrivalTime integer, "
        "Payload blob, HandlerId integer);"
        "create table NotificationHandler (RecordId integer, PrimaryId text);"
    )
    connection.execute(
        "insert into NotificationHandler values (1, ?)",
        ("Microsoft.WindowsStore_8wekyb3d8bbwe!App",))
    connection.execute(
        "insert into NotificationHandler values (2, ?)", ("MSEdge",))
    utf16 = codecs.BOM_UTF16_LE + (
        '<toast><text id="1">Ciao</text><text id="2">Mondo</text></toast>'
    ).encode("utf-16-le")
    connection.execute(
        "insert into Notification values (?, ?, ?, ?)",
        (1, filetime(base + 1), toast("Hello &amp; welcome", "Body   text"), 1))
    connection.execute(
        "insert into Notification values (?, ?, ?, ?)",
        (2, filetime(base + 2), utf16, 2))
    connection.execute(
        "insert into Notification values (?, ?, ?, ?)",
        (3, filetime(base + 3), toast("Only title"), None))
    # Older duplicate of id 2, a malformed payload and the 18-byte placeholder.
    connection.execute(
        "insert into Notification values (?, ?, ?, ?)",
        (2, filetime(base + 0.7), toast("Old duplicate"), 2))
    connection.execute(
        "insert into Notification values (?, ?, ?, ?)",
        (91, filetime(base + 0.5), b"<toast><text>broken", 2))
    connection.execute(
        "insert into Notification values (?, ?, ?, ?)",
        (90, filetime(base + 0.1), b"\x00" * 18, 2))
    connection.commit()
    connection.close()


def main() -> int:
    assert _filetime_to_epoch(0) is None
    assert _filetime_to_epoch(filetime(1_700_000_000)) == 1_700_000_000
    assert _friendly_app("Microsoft.WindowsStore_8wekyb3d8bbwe!App") == "Windows Store"
    assert _friendly_app("MSEdge") == "MSEdge"
    assert _friendly_app(r"C:\Program Files\Foo\FooBar.exe") == "FooBar"
    assert _friendly_app("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify") == "Spotify"
    assert _friendly_app("{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\Microsoft.Windows.Explorer") == "Explorer"
    assert _friendly_app("") == "App"
    assert _valid_aumid("Microsoft.WindowsStore_8wekyb3d8bbwe!App")
    assert not _valid_aumid("") and not _valid_aumid("bad aumid") and not _valid_aumid("a;b")
    print("helpers ok")

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "wpndatabase.db"
        make_db(db)
        provider = NotificationsProvider({}, db)
        items = provider._read()
        assert [item["id"] for item in items] == [3, 2, 1], items
        assert items[0]["app"] == "App"
        assert items[0]["title"] == "Only title" and items[0]["body"] == ""
        assert items[1]["app"] == "MSEdge"
        assert items[1]["title"] == "Ciao" and items[1]["body"] == "Mondo"
        assert items[2]["app"] == "Windows Store"
        assert items[2]["title"] == "Hello & welcome"
        assert items[2]["body"] == "Body text"
        assert abs(items[2]["at"] - 1_700_000_001) < 1
        print("decode, dedupe, order ok")

        seen: list = []
        provider.updated.connect(seen.append)
        provider._poll()
        assert seen[-1]["count"] == 3
        assert seen[-1]["latest_id"] == 3
        provider._poll()
        assert len(seen) == 1, "unchanged list must not emit"
        print("change-only emit ok")

        assert provider.dismiss(1) is False
        assert provider.can_open({"aumid": "bad aumid"}) is False
        assert provider.open_app({"aumid": "bad aumid"}) is False
        provider.start()
        provider.stop()
        print("actions and lifecycle ok")

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "wpndatabase.db"
        make_db(db)
        capped = NotificationsProvider({"notification_rows": 2}, db)
        items = capped._read()
        assert len(items) == 2 and [item["id"] for item in items] == [3, 2]
        print("row cap ok")

    with tempfile.TemporaryDirectory() as tmp:
        missing = NotificationsProvider({}, Path(tmp) / "missing.db")
        missing._poll()
        assert missing.payload() == {"items": [], "latest_id": None, "count": 0}
        missing.start()
        missing.stop()
        print("missing database ok")

    print("notifications check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
