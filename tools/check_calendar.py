"""Self-check for CalendarProvider: ICS parsing, recurrence, cache and errors."""
from __future__ import annotations

import os
import sys
import tempfile
import urllib.error
from datetime import date, datetime, time, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.providers.calendar import (  # noqa: E402
    CalendarProvider, next_events, parse_ics,
)

NOW = 1_800_000_000.0


def _utc(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _local(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).strftime("%Y%m%dT%H%M%S")


def _day(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).strftime("%Y%m%d")


def _zoned(epoch: float, zone: str) -> str:
    return datetime.fromtimestamp(epoch, ZoneInfo(zone)).strftime("%Y%m%dT%H%M%S")


def _event(uid: str, title: str, start: float, end: float,
           extra: tuple[str, ...] = ()) -> str:
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"SUMMARY:{title}",
        f"DTSTART:{_utc(start)}",
        f"DTEND:{_utc(end)}",
        *extra,
        "END:VEVENT",
    ]
    return "\n".join(lines) + "\n"


def _calendar(*events: str, name: str | None = None) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//check//EN"]
    if name:
        lines.append(f"X-WR-CALNAME:{name}")
    lines.extend(events)
    lines.append("END:VCALENDAR")
    return "\n".join(lines)


class _Response:
    def __init__(self, body: str, etag: str | None = None):
        self._body = body.encode("utf-8")
        self.headers = {"ETag": etag} if etag else {}

    def read(self, _size: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def main() -> int:
    text = _calendar(
        _event("e1", "Standup", NOW + 3600, NOW + 7200,
               ("LOCATION:Sala A",
                "DESCRIPTION:Partecipa qui: https://meet.example.com/abc?x=1.",
                "STATUS:CONFIRMED")),
        name="Lavoro",
    )
    events = parse_ics(text)
    assert len(events) == 1, events
    items = next_events(events, NOW)
    assert len(items) == 1
    item = items[0]
    assert set(item) == {"id", "title", "start", "end", "all_day", "location",
                         "join_url", "calendar"}
    assert item["id"] == "e1"
    assert item["title"] == "Standup"
    assert item["start"] == int(NOW + 3600) and item["end"] == int(NOW + 7200)
    assert item["all_day"] is False
    assert item["location"] == "Sala A"
    assert item["join_url"] == "https://meet.example.com/abc?x=1"
    assert item["calendar"] == "Lavoro"
    print("single event, description link and calendar name ok")

    url_event = _calendar(_event(
        "e2", "Call", NOW + 7200, NOW + 9000,
        ("URL;VALUE=URI:https://zoom.example/j/123",
         "DESCRIPTION:https://ignored.example/")))
    item = next_events(parse_ics(url_event), NOW)[0]
    assert item["join_url"] == "https://zoom.example/j/123"
    print("URL property wins over description ok")

    day = date.fromtimestamp(NOW)
    midnight = int(datetime.combine(day, time.min).timestamp())
    all_day = _calendar(
        "BEGIN:VEVENT\nUID:day-1\nSUMMARY:Festivo\n"
        f"DTSTART;VALUE=DATE:{_day(NOW)}\n"
        f"DTEND;VALUE=DATE:{_day(NOW + 86400)}\nEND:VEVENT\n")
    item = next_events(parse_ics(all_day), NOW)[0]
    assert item["all_day"] is True
    assert item["start"] == midnight and item["end"] == midnight + 86400
    print("all-day event ok")

    tzid = _calendar(
        "BEGIN:VEVENT\nUID:tz-1\nSUMMARY:New York\n"
        f"DTSTART;TZID=America/New_York:{_zoned(NOW + 3 * 3600, 'America/New_York')}\n"
        f"DTEND;TZID=America/New_York:{_zoned(NOW + 4 * 3600, 'America/New_York')}\n"
        "END:VEVENT\n")
    item = next_events(parse_ics(tzid), NOW)[0]
    assert item["start"] == int(NOW + 3 * 3600)
    unknown = _calendar(
        "BEGIN:VEVENT\nUID:tz-2\nSUMMARY:Unknown zone\n"
        f"DTSTART;TZID=Nowhere/Invalid:{_local(NOW + 3 * 3600)}\n"
        f"DTEND;TZID=Nowhere/Invalid:{_local(NOW + 4 * 3600)}\nEND:VEVENT\n")
    item = next_events(parse_ics(unknown), NOW)[0]
    assert item["start"] == int(NOW + 3 * 3600)
    windows = _calendar(
        "BEGIN:VEVENT\nUID:tz-3\nSUMMARY:Windows zone\n"
        f"DTSTART;TZID=Eastern Standard Time:{_zoned(NOW + 3 * 3600, 'America/New_York')}\n"
        f"DTEND;TZID=Eastern Standard Time:{_zoned(NOW + 4 * 3600, 'America/New_York')}\n"
        "END:VEVENT\n")
    item = next_events(parse_ics(windows), NOW)[0]
    assert item["start"] == int(NOW + 3 * 3600), item
    print("TZID converted via zoneinfo, Windows alias and local fallback ok")

    cancelled = _calendar(
        _event("bad", "Annullato", NOW + 3600, NOW + 7200,
               ("STATUS:CANCELLED",)),
        _event("good", "Valido", NOW + 3600, NOW + 7200),
    )
    items = next_events(parse_ics(cancelled), NOW)
    assert [item["id"] for item in items] == ["good"]
    print("cancelled events skipped ok")

    malformed = (
        "not a property\n"
        "BEGIN:VEVENT\nUID:no-date\nSUMMARY:Senza data\nEND:VEVENT\n"
        "BEGIN:VEVENT\nUID:bad-date\nSUMMARY:Data rotta\n"
        "DTSTART:not-a-date\nEND:VEVENT\n"
        "BEGIN:VEVENT\nUID:fold\nSUMMARY:Long\n  title\n"
        f"DTSTART:{_utc(NOW + 3600)}\nDTEND:{_utc(NOW + 7200)}\n"
        "BEGIN:VALARM\nDESCRIPTION:https://alarm.example/\nEND:VALARM\n"
        "END:VEVENT\n"
        "BEGIN:VEVENT\nUID:unclosed\nSUMMARY:Aperto\n"
        f"DTSTART:{_utc(NOW + 5400)}\n"
    )
    items = next_events(parse_ics(malformed), NOW)
    assert [item["title"] for item in items] == ["Long title", "Aperto"], items
    assert all(item["join_url"] == "" for item in items)
    print("malformed lines, folding, alarms and unclosed event ok")

    weekly = _calendar(_event(
        "week-1", "Weekly", NOW + 86400, NOW + 86400 + 1800,
        ("RRULE:FREQ=WEEKLY;COUNT=3",)))
    items = next_events(parse_ics(weekly), NOW, limit=10)
    assert len(items) == 3, items
    starts = [item["start"] for item in items]
    assert starts == [int(NOW + 86400 + index * 7 * 86400) for index in range(3)]
    assert items[0]["id"] == "week-1"
    assert items[1]["id"] == f"week-1@{starts[1]}"
    print("weekly COUNT recurrence ok")

    daily_start = NOW + 3600
    until = daily_start + 2 * 86400
    daily = _calendar(_event(
        "daily-1", "Daily", daily_start, daily_start + 900,
        (f"RRULE:FREQ=DAILY;UNTIL={_utc(until)}",)))
    items = next_events(parse_ics(daily), NOW, limit=10)
    assert [item["start"] for item in items] == [
        int(daily_start + index * 86400) for index in range(3)]
    print("daily UNTIL recurrence ok")

    date_until = _calendar(_event(
        "date-until", "Date UNTIL", daily_start, daily_start + 900,
        (f"RRULE:FREQ=DAILY;UNTIL={_day(until)}",)))
    items = next_events(parse_ics(date_until), NOW, limit=10)
    assert len(items) == 3, items
    print("date-only UNTIL includes the final day ok")

    dst_now = int(datetime(2027, 3, 1, 8, 0,
                           tzinfo=ZoneInfo("America/New_York")).timestamp())
    dst_event = _calendar(
        "BEGIN:VEVENT\nUID:dst-1\nSUMMARY:DST weekly\n"
        "DTSTART;TZID=America/New_York:20270308T090000\n"
        "DTEND;TZID=America/New_York:20270308T100000\n"
        "RRULE:FREQ=WEEKLY;COUNT=3\nEND:VEVENT\n")
    items = next_events(parse_ics(dst_event), dst_now, horizon_days=30, limit=10)
    assert len(items) == 3, items
    zone = ZoneInfo("America/New_York")
    assert [datetime.fromtimestamp(item["start"], zone).strftime("%H:%M")
            for item in items] == ["09:00", "09:00", "09:00"], items
    print("weekly TZID recurrence keeps the wall clock across DST ok")

    byday = _calendar(_event(
        "byday-1", "Weekdays", NOW + 3600, NOW + 7200,
        ("RRULE:FREQ=DAILY;COUNT=5;BYDAY=MO,TU,WE,TH,FR",)))
    items = next_events(parse_ics(byday), NOW, limit=10)
    assert len(items) == 1, "BYDAY must not invent weekend occurrences"

    duration = _calendar(
        "BEGIN:VEVENT\nUID:dur-1\nSUMMARY:Duration\n"
        f"DTSTART:{_utc(NOW + 3600)}\nDURATION:PT90M\nEND:VEVENT\n")
    item = next_events(parse_ics(duration), NOW)[0]
    assert item["end"] - item["start"] == 5400, item

    exdate = _calendar(_event(
        "ex-1", "Excluded", NOW + 86400, NOW + 86400 + 1800,
        ("RRULE:FREQ=WEEKLY;COUNT=3", f"EXDATE:{_utc(NOW + 86400 + 7 * 86400)}")))
    items = next_events(parse_ics(exdate), NOW, limit=10)
    assert [item["start"] for item in items] == [
        int(NOW + 86400), int(NOW + 86400 + 14 * 86400)], items
    print("BYDAY safety, DURATION and EXDATE ok")

    monthly = _calendar(_event(
        "month-1", "Monthly", NOW + 3600, NOW + 7200,
        ("RRULE:FREQ=MONTHLY;COUNT=5",)))
    assert len(next_events(parse_ics(monthly), NOW, limit=10)) == 1
    old = _calendar(_event(
        "old-1", "Old", NOW - 10 * 86400, NOW - 10 * 86400 + 600,
        ("RRULE:FREQ=DAILY;COUNT=2",)))
    assert next_events(parse_ics(old), NOW) == []
    zero = _calendar(_event(
        "zero-1", "Zero", NOW + 3600, NOW + 7200,
        ("RRULE:FREQ=DAILY;COUNT=0",)))
    assert next_events(parse_ics(zero), NOW) == []
    many = _calendar(_event(
        "many-1", "Many", NOW + 86400, NOW + 86400 + 600,
        ("RRULE:FREQ=DAILY;COUNT=250",)))
    assert len(next_events(parse_ics(many), NOW, limit=100)) == 30
    print("unsupported/expired recurrence and iteration cap ok")

    blocks = [
        _event(f"ev{i}", f"Title {i}", NOW + i * 86400, NOW + i * 86400 + 600)
        for i in (4, 1, 5, 2, 3)
    ]
    items = next_events(parse_ics(_calendar(*blocks)), NOW, limit=3)
    assert [item["title"] for item in items] == ["Title 1", "Title 2", "Title 3"]
    assert next_events(parse_ics(_calendar(*blocks)), NOW, limit=0) == []
    duplicate = parse_ics(_calendar(blocks[1], blocks[1]))
    assert len(next_events(duplicate, NOW, limit=5)) == 1
    far = _calendar(_event("far", "Far", NOW + 31 * 86400, NOW + 31 * 86400 + 600))
    near = _calendar(_event("near", "Near", NOW + 29 * 86400, NOW + 29 * 86400 + 600))
    assert next_events(parse_ics(far), NOW) == []
    assert len(next_events(parse_ics(near), NOW)) == 1
    print("sorting, cap, dedupe and horizon ok")

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "cal.ics"
        path.write_text(_calendar(
            _event("local-1", "Pranzo", NOW + 3600, NOW + 7200)), encoding="utf-8")
        provider = CalendarProvider(
            {"calendar_ics": str(path), "calendar_poll_ms": 300000},
            now_fn=lambda: NOW)
        seen: list = []
        provider.updated.connect(seen.append)
        provider._poll()
        payload = provider.payload()
        assert payload["error"] is None and len(payload["items"]) == 1, payload
        assert payload["items"][0]["calendar"] == "cal"
        assert seen[-1] == payload
        with patch.object(Path, "read_text",
                          side_effect=AssertionError("cache miss")):
            provider._poll()
        assert provider.payload()["items"] == payload["items"]
        path.unlink()
        provider._poll()
        assert provider.payload()["items"] == payload["items"]
        assert provider.payload()["error"] is not None
        assert seen[-1]["error"] is not None
        print("local file, mtime cache and error fallback ok")

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "not-calendar.ics"
        path.write_text("<html>login required</html>", encoding="utf-8")
        provider = CalendarProvider({"calendar_ics": str(path)},
                                    now_fn=lambda: NOW)
        provider._poll()
        assert provider.payload()["items"] == []
        assert provider.payload()["error"] is not None
        print("HTML body is rejected instead of silently empty ok")

    with tempfile.TemporaryDirectory() as tmp:
        ics = _calendar(_event("url-1", "Web", NOW + 3600, NOW + 7200))
        calls: list = []

        def fake_urlopen(request, timeout=8):
            calls.append((request, timeout))
            if len(calls) == 1:
                return _Response(ics, '"v1"')
            if len(calls) == 2:
                raise urllib.error.HTTPError(
                    request.full_url, 304, "Not Modified", {}, None)
            raise OSError("offline")

        provider = CalendarProvider(
            {"calendar_ics": "https://example.test/cal.ics"},
            now_fn=lambda: NOW)
        with patch("dynamic_island.providers.calendar.urllib.request.urlopen",
                   fake_urlopen):
            provider._poll()
            assert provider.payload()["error"] is None
            assert provider.payload()["items"][0]["id"] == "url-1"
            assert provider.payload()["items"][0]["calendar"] == "example.test"
            provider._poll()
            assert provider.payload()["error"] is None
            assert provider.payload()["items"][0]["id"] == "url-1"
            provider._poll()
            assert provider.payload()["error"] is not None
            assert provider.payload()["items"][0]["id"] == "url-1"
        assert len(calls) == 3 and calls[0][1] == 8
        print("mocked URL, etag 304 and offline fallback ok")

    provider = CalendarProvider({"calendar_ics": ""}, now_fn=lambda: NOW)
    provider._poll()
    assert provider.payload() == {"items": [], "error": None, "at": NOW}
    provider.start()
    assert provider._thread is not None
    provider.stop()
    assert provider._thread is None
    provider.start()
    assert provider._thread is not None and provider._thread.is_alive()
    provider.stop()
    print("empty source and thread restart lifecycle ok")

    print("calendar check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
