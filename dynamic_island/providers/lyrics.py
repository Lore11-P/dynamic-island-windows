"""Synchronized lyrics from LRCLIB, cached on disk.

The cache stores both lyrics and definitive "no lyrics" answers; network
failures are not cached and are retried only after a track change.
"""
from __future__ import annotations

import bisect
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .. import config

GET_URL = "https://lrclib.net/api/get"
SEARCH_URL = "https://lrclib.net/api/search"
CACHE_LIMIT = 100
_TIMESTAMP = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_OFFSET = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.IGNORECASE)


def parse_lrc(text: str) -> list[tuple[float, str]]:
    """Parse LRC lines into sorted, deduplicated (seconds, text) pairs."""
    if not isinstance(text, str):
        return []
    text = text.lstrip("\ufeff")
    offset = 0.0
    match = _OFFSET.search(text)
    if match:
        offset = int(match.group(1)) / 1000.0
    entries: list[tuple[float, str]] = []
    for raw in text.splitlines():
        stamps = list(_TIMESTAMP.finditer(raw))
        if not stamps:
            continue
        lyric = _TIMESTAMP.sub("", raw).strip()
        if not lyric:
            continue
        for stamp in stamps:
            seconds = int(stamp.group(1)) * 60 + int(stamp.group(2))
            fraction = stamp.group(3)
            if fraction:
                seconds += int(fraction) / (10 ** len(fraction))
            entries.append((round(max(0.0, seconds + offset), 3), lyric))
    entries.sort(key=lambda item: (item[0], item[1]))
    result: list[tuple[float, str]] = []
    seen: set[tuple[float, str]] = set()
    for entry in entries:
        if entry not in seen:
            seen.add(entry)
            result.append(entry)
    return result


def cache_key(title: str, artist: str, duration_s: float | None) -> str:
    try:
        duration = max(0, int(round(float(duration_s or 0))))
    except (TypeError, ValueError):
        duration = 0
    return json.dumps(
        [str(title or "").strip().lower(), str(artist or "").strip().lower(), duration],
        ensure_ascii=False,
    )


def _http_json(url: str):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "DynamicIsland/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def _get_or_404(url: str):
    try:
        return _http_json(url)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 404):
            return None
        raise


class LyricsProvider(QObject):
    """Fetches synced lyrics for the current media track."""

    updated = Signal(object)

    def __init__(self, cfg: dict | None = None, data_dir: Path | str | None = None):
        super().__init__()
        self._cfg = cfg or {}
        try:
            self._interval = max(
                0.2, float(self._cfg.get("lyrics_poll_ms", 700)) / 1000.0)
        except (TypeError, ValueError):
            self._interval = 0.7
        base = Path(data_dir) if data_dir is not None else Path(config.DATA_DIR)
        self._cache_path = base / "lyrics.json"
        self._cache: dict[str, list[tuple[float, str]]] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._track: tuple[str, str, int] = ("", "", 0)
        self._seq = 0
        self._done_seq = 0
        self._lines: list[tuple[float, str]] = []
        self._times: list[float] = []
        self._emitted: tuple[str, str, tuple] | None = None
        self._payload: dict = {"title": "", "artist": "", "have_lyrics": False, "lines": []}
        self._log = lambda *a: None
        self._load_cache()

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="lyrics", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(2.0)

    def set_track(self, title: str, artist: str, duration_s: float | None) -> None:
        title = str(title or "").strip()
        artist = str(artist or "").strip()
        try:
            duration = max(0, int(round(float(duration_s or 0))))
        except (TypeError, ValueError):
            duration = 0
        track = (title, artist, duration)
        with self._lock:
            if track == self._track:
                return
            self._track = track
            self._seq += 1
            self._payload = {
                "title": title, "artist": artist, "duration": duration,
                "seq": self._seq, "have_lyrics": False, "lines": [],
            }
            self._lines = []
            self._times = []
            self._emitted = (title, artist, ())
            self.updated.emit(self._payload)
        self._wake.set()

    def payload(self) -> dict:
        with self._lock:
            return {**self._payload, "lines": list(self._payload["lines"])}

    def line_at(self, position_s: float) -> str:
        try:
            position = float(position_s)
        except (TypeError, ValueError):
            return ""
        with self._lock:
            lines, times = self._lines, self._times
        index = bisect.bisect_right(times, position) - 1
        return lines[index][1] if index >= 0 else ""

    def next_line(self, position_s: float) -> str:
        try:
            position = float(position_s)
        except (TypeError, ValueError):
            return ""
        with self._lock:
            lines, times = self._lines, self._times
        index = bisect.bisect_right(times, position)
        return lines[index][1] if index < len(lines) else ""

    # ------------------------------------------------------------- worker
    def _run(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                track, seq = self._track, self._seq
            if seq != self._done_seq:
                self._done_seq = seq
                try:
                    self._resolve(track, seq)
                except Exception as exc:
                    self._log(f"lyrics error: {exc}")
                continue
            self._wake.wait(self._interval)
            self._wake.clear()

    def _resolve(self, track: tuple[str, str, int], seq: int) -> None:
        title, artist, duration = track
        if not title:
            self._publish(track, [], seq)
            return
        key = cache_key(title, artist, duration)
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None:
            self._publish(track, cached, seq)
            return
        try:
            lines = self._fetch(title, artist, duration)
        except Exception:
            # Network/server failure: keep it out of the cache and retry on track change.
            if seq == self._seq and not self._stop.is_set():
                self._publish(track, [], seq)
            return
        lines = lines or []
        self._store(key, lines)
        if seq == self._seq and not self._stop.is_set():
            self._publish(track, lines, seq)

    def _fetch(self, title: str, artist: str, duration: int) -> list[tuple[float, str]] | None:
        if not title:
            return None
        query = {"artist_name": artist, "track_name": title}
        data = None
        if duration > 0 and artist:
            query["duration"] = str(duration)
            data = _get_or_404(f"{GET_URL}?{urllib.parse.urlencode(query)}")
        synced = data.get("syncedLyrics") if isinstance(data, dict) else None
        if isinstance(synced, str) and synced.strip():
            return parse_lrc(synced)
        query.pop("duration", None)
        data = _get_or_404(f"{SEARCH_URL}?{urllib.parse.urlencode(query)}")
        if isinstance(data, list):
            for item in data:
                synced = item.get("syncedLyrics") if isinstance(item, dict) else None
                if isinstance(synced, str) and synced.strip():
                    return parse_lrc(synced)
        return None

    def _publish(self, track: tuple[str, str, int], lines: list[tuple[float, str]],
                 seq: int) -> None:
        title, artist, duration = track
        lines = list(lines)
        key = (title, artist, tuple(lines))
        with self._lock:
            if seq != self._seq or key == self._emitted:
                return
            self._emitted = key
            self._lines = lines
            self._times = [line[0] for line in lines]
            self._payload = {
                "title": title,
                "artist": artist,
                "duration": int(duration),
                "seq": seq,
                "have_lyrics": bool(lines),
                "lines": list(lines),
            }
            self.updated.emit(self._payload)

    # -------------------------------------------------------------- cache
    def _load_cache(self) -> None:
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(raw, dict):
            return
        for key, entry in raw.items():
            lines = entry.get("lines") if isinstance(entry, dict) else None
            if not isinstance(key, str) or not isinstance(lines, list):
                continue
            parsed: list[tuple[float, str]] = []
            for item in lines:
                if (isinstance(item, list) and len(item) == 2
                        and isinstance(item[1], str)):
                    try:
                        parsed.append((float(item[0]), item[1]))
                    except (TypeError, ValueError):
                        continue
            self._cache[key] = parsed
        self._trim()

    def _store(self, key: str, lines: list[tuple[float, str]]) -> None:
        with self._lock:
            self._cache[key] = list(lines)
            self._trim()
            data = {
                k: {"lines": [[t, text] for t, text in v]}
                for k, v in self._cache.items()
            }
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self._cache_path.with_suffix(self._cache_path.suffix + ".tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self._cache_path)
        except OSError as exc:
            self._log(f"lyrics cache write error: {exc}")

    def _trim(self) -> None:
        if len(self._cache) <= CACHE_LIMIT:
            return
        # LRU-ish: JSON has no timestamps, so insertion order is the best signal.
        for key in list(self._cache)[: len(self._cache) - CACHE_LIMIT]:
            self._cache.pop(key, None)
