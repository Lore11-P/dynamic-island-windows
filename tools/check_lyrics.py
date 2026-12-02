"""Self-check for LyricsProvider: LRC parsing, cache and mocked LRCLIB."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import urllib.error
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.providers.lyrics import (  # noqa: E402
    LyricsProvider, cache_key, parse_lrc,
)


def _mock_http(handlers):
    def fake(url):
        for fragment, result in handlers:
            if fragment in url:
                if isinstance(result, Exception):
                    raise result
                return result
        raise AssertionError(f"unexpected URL {url}")
    return fake


def main() -> int:
    lines = parse_lrc(
        "[ar:Demo]\n"
        "[offset:+250]\n"
        "[00:01.00][00:03.50]Hello\n"
        "[00:02.25] World \n"
        "\n"
        "[00:03.50]Hello\n"
    )
    assert lines == [(1.25, "Hello"), (2.5, "World"), (3.75, "Hello")], lines
    assert parse_lrc("[offset:-500]\n[00:00.20]x") == [(0.0, "x")]
    assert parse_lrc("[01:02]minute\n[00:01.5]half") == [(1.5, "half"), (62.0, "minute")]
    assert parse_lrc("no timestamps here") == []
    print("lrc parse ok")

    with tempfile.TemporaryDirectory() as tmp:
        provider = LyricsProvider({}, tmp)
        provider._lines = [(1.0, "a"), (2.0, "b")]
        provider._times = [1.0, 2.0]
        assert provider.line_at(0.9) == ""
        assert provider.line_at(1.0) == "a"
        assert provider.line_at(1.9) == "a"
        assert provider.line_at(2.0) == "b"
        assert provider.next_line(1.0) == "b"
        assert provider.next_line(2.0) == ""
        print("line lookup ok")

        provider = LyricsProvider({}, tmp)
        with patch("dynamic_island.providers.lyrics._http_json", _mock_http([
            ("/api/get", {"syncedLyrics": "[00:01.00]one\n[00:02.00]two\n"}),
        ])):
            assert provider._fetch("Song", "Artist", 120) == [(1.0, "one"), (2.0, "two")]
        with patch("dynamic_island.providers.lyrics._http_json", _mock_http([
            ("/api/get", {"syncedLyrics": None}),
            ("/api/search", [
                {"syncedLyrics": None},
                {"syncedLyrics": "[00:05.00]found"},
            ]),
        ])):
            assert provider._fetch("Song", "Artist", 0) == [(5.0, "found")]
        not_found = urllib.error.HTTPError("https://lrclib.net", 404, "no", None, None)
        with patch("dynamic_island.providers.lyrics._http_json", _mock_http([
            ("/api/get", not_found),
            ("/api/search", []),
        ])):
            assert provider._fetch("Missing", "Nobody", 90) is None
        print("http fallback ok")

        provider = LyricsProvider({}, tmp)
        provider.set_track("Offline", "Artist", 200)
        with patch("dynamic_island.providers.lyrics._http_json",
                   side_effect=OSError("offline")):
            provider._resolve(provider._track, provider._seq)
        assert provider.payload()["have_lyrics"] is False
        assert cache_key("Offline", "Artist", 200) not in provider._cache
        print("network failure not cached ok")

    with tempfile.TemporaryDirectory() as tmp:
        key = cache_key("Cached", "Singer", 180)
        payload = {
            key: {"lines": [[1.0, "first"], [2.5, "second"]]},
        }
        Path(tmp, "lyrics.json").write_text(json.dumps(payload), encoding="utf-8")
        provider = LyricsProvider({}, tmp)
        provider.set_track("Cached", "Singer", 180)
        provider._resolve(provider._track, provider._seq)
        result = provider.payload()
        assert result["title"] == "Cached" and result["have_lyrics"] is True
        assert result["lines"] == [(1.0, "first"), (2.5, "second")]
        assert provider.line_at(2.6) == "second"
        assert provider.next_line(1.0) == "second"
        print("cache reload ok")

    with tempfile.TemporaryDirectory() as tmp:
        key = cache_key("NoLyrics", "Singer", 60)
        Path(tmp, "lyrics.json").write_text(
            json.dumps({key: {"lines": []}}), encoding="utf-8")
        provider = LyricsProvider({}, tmp)
        provider.set_track("NoLyrics", "Singer", 60)
        provider._resolve(provider._track, provider._seq)
        assert provider.payload()["have_lyrics"] is False
        assert provider.line_at(5.0) == ""
        provider.start()
        provider.stop()
        print("empty lyrics and thread lifecycle ok")

    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "lyrics.json").write_text("{corrupt", encoding="utf-8")
        provider = LyricsProvider({}, tmp)
        assert provider._cache == {}
        print("corrupt cache tolerated")

    print("lyrics check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
