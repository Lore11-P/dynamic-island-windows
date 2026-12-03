"""Next events from a local or remote iCalendar file (stdlib only)."""
from __future__ import annotations

import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PySide6.QtCore import QObject, Signal

from ..i18n import t

HORIZON_DAYS = 30
MAX_ITERATIONS = 200
MAX_BYTES = 5_000_000
_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_DATE = re.compile(
    r"^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?)?(Z)?$", re.IGNORECASE)
_DURATION = re.compile(
    r"^P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$",
    re.IGNORECASE)
_TZID_ALIASES = {
    "Eastern Standard Time": "America/New_York",
    "Central Standard Time": "America/Chicago",
    "Mountain Standard Time": "America/Denver",
    "Pacific Standard Time": "America/Los_Angeles",
    "GMT Standard Time": "Europe/London",
    "W. Europe Standard Time": "Europe/Berlin",
    "Romance Standard Time": "Europe/Paris",
    "Central Europe Standard Time": "Europe/Budapest",
    "Central European Standard Time": "Europe/Warsaw",
    "E. Europe Standard Time": "Europe/Chisinau",
    "FLE Standard Time": "Europe/Kiev",
    "Tokyo Standard Time": "Asia/Tokyo",
    "China Standard Time": "Asia/Shanghai",
    "India Standard Time": "Asia/Kolkata",
    "AUS Eastern Standard Time": "Australia/Sydney",
    "New Zealand Standard Time": "Pacific/Auckland",
}


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _unescape(value: str) -> str:
    return (value.replace("\\N", " ").replace("\\n", " ")
            .replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\"))


def _split_line(line: str) -> tuple[str, dict[str, str], str] | None:
    quoted = False
    colon = -1
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ":" and not quoted:
            colon = index
            break
    if colon < 0:
        return None
    head, value = line[:colon], line[colon + 1:]
    parts = head.split(";")
    name = parts[0].strip().upper()
    if not name:
        return None
    params: dict[str, str] = {}
    for part in parts[1:]:
        if "=" in part:
            key, val = part.split("=", 1)
            params[key.strip().upper()] = val.strip().strip('"')
    return name, params, value


def _parse_datetime_moment(
        value: str, params: dict[str, str]
) -> tuple[int, bool, datetime | None] | None:
    text = value.strip()
    if not text:
        return None
    all_day = params.get("VALUE", "").upper() == "DATE" or "T" not in text.upper()
    match = _DATE.match(text)
    if not match:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        return int(parsed.timestamp()), all_day, parsed
    year, month, day, hour, minute, second, zulu = match.groups()
    zone = timezone.utc if zulu else None
    if zone is None and not all_day:
        tzid = (params.get("TZID") or "").strip()
        if tzid:
            tzid = _TZID_ALIASES.get(tzid, tzid)
            try:
                zone = ZoneInfo(tzid)
            except (ZoneInfoNotFoundError, ValueError, OSError):
                zone = None  # unknown TZID: keep the old local-time fallback
    try:
        moment = datetime(
            int(year), int(month), int(day),
            int(hour or 0), int(minute or 0), int(second or 0),
            tzinfo=zone,
        )
    except ValueError:
        return None
    return int(moment.timestamp()), all_day, moment


def _parse_datetime(value: str, params: dict[str, str]) -> tuple[int, bool] | None:
    parsed = _parse_datetime_moment(value, params)
    return (parsed[0], parsed[1]) if parsed is not None else None


def _parse_duration(value: str) -> int | None:
    match = _DURATION.match((value or "").strip())
    if not match:
        return None
    weeks, days, hours, minutes, seconds = (
        int(part) if part else 0 for part in match.groups())
    total = weeks * 604800 + days * 86400 + hours * 3600 + minutes * 60 + seconds
    return total if total > 0 else None


def _clean_url(value: str) -> str:
    text = (value or "").strip()
    return text if re.match(r"^https?://", text, re.IGNORECASE) else ""


def _extract_url(value: str) -> str:
    match = _URL.search(value or "")
    return match.group(0).rstrip(".,;)]}") if match else ""


def _parse_rule(value: str) -> dict | None:
    parts: dict[str, str] = {}
    for part in (value or "").split(";"):
        if "=" in part:
            key, val = part.split("=", 1)
            parts[key.strip().upper()] = val.strip()
    if not parts:
        return None
    try:
        interval = max(1, min(52, int(parts.get("INTERVAL", "1"))))
    except (TypeError, ValueError):
        interval = 1
    count = None
    try:
        if "COUNT" in parts:
            count = max(0, int(parts["COUNT"]))
    except (TypeError, ValueError):
        count = None
    until = None
    if "UNTIL" in parts:
        parsed = _parse_datetime(parts["UNTIL"], {})
        if parsed:
            until = parsed[0]
            if "T" not in parts["UNTIL"].upper():
                until += 86399  # date-only UNTIL includes the whole day
    byday = []
    raw_byday = (parts.get("BYDAY") or "").upper()
    days = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
    for part in raw_byday.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            first, last = part.split("-", 1)
            if first in days and last in days:
                start = days[first]
                end = days[last]
                if start <= end:
                    byday.extend(range(start, end + 1))
        elif part in days:
            byday.append(days[part])
    return {
        "freq": parts.get("FREQ", "").upper(),
        "interval": interval,
        "count": count,
        "until": until,
        "byday": sorted(set(byday)),
    }


def _build_event(props: list[tuple[str, dict[str, str], str]],
                 calendar: str) -> dict | None:
    values: dict[str, tuple[dict[str, str], str]] = {}
    for name, params, value in props:
        if name in ("DTSTART", "DTEND", "DURATION", "SUMMARY", "LOCATION", "URL",
                    "DESCRIPTION", "UID", "STATUS", "RRULE", "EXDATE"):
            values[name] = (params, value)
    if "DTSTART" not in values:
        return None
    start_parsed = _parse_datetime_moment(
        values["DTSTART"][1], values["DTSTART"][0])
    if start_parsed is None:
        return None
    start, all_day, start_moment = start_parsed
    end = None
    end_moment = None
    if "DTEND" in values:
        end_parsed = _parse_datetime_moment(
            values["DTEND"][1], values["DTEND"][0])
        if end_parsed is not None:
            end, _end_all_day, end_moment = end_parsed
    if end is None and "DURATION" in values:
        duration = _parse_duration(values["DURATION"][1])
        if duration is not None:
            end = start + duration
            if start_moment is not None:
                end_moment = start_moment + timedelta(seconds=duration)
    if end is None or end <= start:
        end = start + (86400 if all_day else 3600)
        if start_moment is not None:
            end_moment = start_moment + timedelta(
                seconds=(86400 if all_day else 3600))
    exdates: set[int] = set()
    if "EXDATE" in values:
        params, raw = values["EXDATE"]
        for part in raw.split(","):
            parsed = _parse_datetime(part.strip(), params)
            if parsed is not None:
                exdates.add(parsed[0])
    status = values.get("STATUS", ({}, ""))[1].strip().upper()
    if status == "CANCELLED":
        return None
    title = _unescape(values.get("SUMMARY", ({}, ""))[1]).strip() or t("Senza titolo")
    location = _unescape(values.get("LOCATION", ({}, ""))[1]).strip()
    join_url = _clean_url(values.get("URL", ({}, ""))[1])
    if not join_url:
        join_url = _extract_url(_unescape(
            values.get("DESCRIPTION", ({}, ""))[1]))
    uid = _unescape(values.get("UID", ({}, ""))[1]).strip()
    base_id = uid or f"{calendar}:{title}:{start}"
    return {
        "id": base_id,
        "title": title,
        "start": start,
        "end": end,
        "all_day": bool(all_day),
        "location": location,
        "join_url": join_url,
        "calendar": calendar,
        "_base_id": base_id,
        "_rule": _parse_rule(values.get("RRULE", ({}, ""))[1]),
        "_start_moment": start_moment,
        "_end_moment": end_moment,
        "_exdates": exdates,
    }


def parse_ics(text: str, calendar: str | None = None) -> list[dict]:
    """Parse VEVENTs, tolerating malformed lines and an unclosed last event."""
    events: list[dict] = []
    name = calendar or t("Calendario")
    props: list[tuple[str, dict[str, str], str]] | None = None
    in_alarm = False
    for line in _unfold(text):
        upper = line.strip().upper()
        if props is None:
            if upper == "BEGIN:VEVENT":
                props = []
                in_alarm = False
                continue
            if upper.startswith("X-WR-CALNAME"):
                parsed = _split_line(line)
                if parsed and parsed[0] == "X-WR-CALNAME":
                    value = _unescape(parsed[2]).strip()
                    if value:
                        name = value
            continue
        if upper == "BEGIN:VALARM":
            in_alarm = True
            continue
        if upper == "END:VALARM":
            in_alarm = False
            continue
        if upper == "END:VEVENT":
            event = _build_event(props, name)
            if event:
                events.append(event)
            props = None
            in_alarm = False
            continue
        if in_alarm:
            continue
        parsed = _split_line(line)
        if parsed:
            props.append(parsed)
    if props:
        event = _build_event(props, name)
        if event:
            events.append(event)
    return events


def _item(event: dict, start: int, end: int, index: int) -> dict:
    base_id = event["_base_id"]
    return {
        "id": base_id if index == 0 else f"{base_id}@{start}",
        "title": event["title"],
        "start": start,
        "end": end,
        "all_day": event["all_day"],
        "location": event["location"],
        "join_url": event["join_url"],
        "calendar": event["calendar"],
    }


def _expand(event: dict, now: float, horizon_end: float) -> list[dict]:
    start = int(event["start"])
    end = int(event["end"])
    duration = max(0, end - start)
    rule = event.get("_rule")
    exdates = event.get("_exdates") or set()
    if isinstance(rule, dict) and rule.get("count") == 0:
        return []
    if (not isinstance(rule, dict)
            or rule.get("freq") not in ("DAILY", "WEEKLY")):
        return [] if start in exdates else [_item(event, start, end, 0)]
    if rule.get("byday"):
        # shortcut: BYDAY is not expanded; one occurrence beats emitting weekends.
        return [] if start in exdates else [_item(event, start, end, 0)]
    step_days = (7 if rule["freq"] == "WEEKLY" else 1) * rule["interval"]
    step = step_days * 86400
    count = rule.get("count")
    until = rule.get("until")
    index = 0
    wall = event.get("_start_moment")
    if not isinstance(wall, datetime):
        wall = None
    if start < now - duration:
        jumps = int(math.ceil((now - duration - start) / step))
        index = jumps
        if wall is not None:
            wall = wall + timedelta(days=step_days * jumps)
            start = int(wall.timestamp())
            end = start + duration
        else:
            start += jumps * step
            end = start + duration
    if count is not None and index >= count:
        return []
    items: list[dict] = []
    iterations = 0
    while start <= horizon_end and iterations < MAX_ITERATIONS:
        if count is not None and index >= count:
            break
        if until is not None and start > until:
            break
        if start not in exdates:
            items.append(_item(event, start, end, index))
        if wall is not None:
            wall = wall + timedelta(days=step_days)
            start = int(wall.timestamp())
            end = start + duration
        else:
            start += step
            end = start + duration
        index += 1
        iterations += 1
    return items


def next_events(events: list[dict], now: float, horizon_days: int = HORIZON_DAYS,
                limit: int = 3) -> list[dict]:
    """Expand recurrences and return upcoming events, sorted and capped."""
    limit = max(0, int(limit))
    if limit == 0:
        return []
    horizon_end = now + max(0, int(horizon_days)) * 86400
    items: list[dict] = []
    for event in events:
        for item in _expand(event, now, horizon_end):
            if item["end"] >= now and item["start"] <= horizon_end:
                items.append(item)
    items.sort(key=lambda item: (item["start"], item["title"].lower()))
    out: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for item in items:
        key = (item["id"], item["start"])
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
        if len(out) >= limit:
            break
    return out


def _source_label(source: str) -> str:
    if source.lower().startswith(("http://", "https://")):
        return urllib.parse.urlsplit(source).hostname or t("Calendario")
    path = Path(source)
    return path.stem or path.name or t("Calendario")


class CalendarProvider(QObject):
    """Polls one local or remote ICS source and emits the next few events."""

    updated = Signal(object)

    def __init__(self, cfg: dict | None = None, now_fn=None):
        super().__init__()
        self._cfg = cfg or {}
        try:
            interval = float(self._cfg.get("calendar_poll_ms", 300000)) / 1000.0
        except (TypeError, ValueError):
            interval = 300.0
        self._interval = max(5.0, interval)
        try:
            self._limit = max(0, int(self._cfg.get("max_calendar_rows", 3)))
        except (TypeError, ValueError):
            self._limit = 3
        self._now = now_fn or time.time
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._log = lambda *a: None
        self._local_cache: dict[str, tuple[tuple[int, int], str]] = {}
        self._remote_cache: dict[str, tuple[str, str | None]] = {}
        self._items: list[dict] = []
        self._signature: tuple | None = None
        self._payload: dict = {"items": [], "error": None, "at": 0.0}

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="calendar", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(2.0)

    def payload(self) -> dict:
        return {**self._payload, "items": [dict(item) for item in self._payload["items"]]}

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._poll()
            except Exception as exc:
                self._log(f"calendar error: {type(exc).__name__}")
            self._stop.wait(self._interval)

    def _poll(self) -> None:
        source = str(self._cfg.get("calendar_ics") or "").strip()
        if not source:
            self._items = []
            self._publish(None)
            return
        try:
            text = self._read(source)
            if "BEGIN:VCALENDAR" not in text.upper():
                raise ValueError("not an iCalendar document")
            events = parse_ics(text, _source_label(source))
            self._items = next_events(events, self._now(), limit=self._limit)
        except Exception as exc:
            self._log(f"calendar error: {type(exc).__name__}")
            self._publish(t("Calendario non disponibile"))
            return
        self._publish(None)

    def _publish(self, error: str | None) -> None:
        payload = {"items": list(self._items), "error": error, "at": self._now()}
        self._payload = payload
        signature = (repr(self._items), error)
        if signature == self._signature:
            return
        self._signature = signature
        self.updated.emit(payload)

    def _read(self, source: str) -> str:
        if source.lower().startswith(("http://", "https://")):
            return self._read_url(source)
        return self._read_local(source)

    def _read_local(self, source: str) -> str:
        path = Path(source).expanduser()
        stat = path.stat()
        if not path.is_file():
            raise OSError("not a file")
        signature = (stat.st_mtime_ns, stat.st_size)
        if stat.st_size > MAX_BYTES:
            raise ValueError("calendar too large")
        key = str(path)
        cached = self._local_cache.get(key)
        if cached and cached[0] == signature:
            return cached[1]
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        self._local_cache[key] = (signature, text)
        return text

    def _read_url(self, url: str) -> str:
        cached = self._remote_cache.get(url)
        headers = {
            "User-Agent": "DynamicIsland/1.0",
            "Accept": "text/calendar, text/plain;q=0.9, */*;q=0.5",
        }
        if cached and cached[1]:
            headers["If-None-Match"] = cached[1]
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                raw = response.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    raise ValueError("calendar too large")
                text = raw.decode("utf-8-sig", "replace")
                etag = response.headers.get("ETag") if response.headers else None
        except urllib.error.HTTPError as exc:
            if exc.code == 304 and cached:
                return cached[0]
            raise
        self._remote_cache[url] = (text, etag)
        return text
