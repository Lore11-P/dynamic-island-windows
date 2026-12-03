"""Self-check for QuotasProvider: local Codex/Claude/Cursor data only."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.providers.quotas import (  # noqa: E402
    MAX_ROWS, QuotasProvider, _epoch, _finalize,
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _codex_line(primary: float, secondary: float | None = None,
                stamp: str = "2026-12-02T10:00:00Z") -> str:
    limits = {
        "plan_type": "plus",
        "primary": {
            "used_percent": primary,
            "window_minutes": 300,
            "resets_in_seconds": 3600,
        },
    }
    if secondary is not None:
        limits["secondary"] = {
            "used_percent": secondary,
            "window_minutes": 10080,
            "resets_in_seconds": 86400,
        }
    return json.dumps({
        "timestamp": stamp,
        "type": "event_msg",
        "payload": {"type": "token_count", "rate_limits": limits},
    })


def _provider(root: Path, **kwargs) -> QuotasProvider:
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    kwargs.setdefault("cursor_db", root / "missing.vscdb")
    return QuotasProvider({}, home=home,
                          codex_home=root / "codex", **kwargs)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        provider = _provider(root)
        sessions = root / "codex" / "sessions" / "2026" / "12" / "02"
        newer = sessions / "rollout-new.jsonl"
        older = sessions / "rollout-old.jsonl"
        _write(newer, _codex_line(42.0, 12.5) + "\n")
        _write(older, _codex_line(99.0) + "\n")
        now = time.time()
        os.utime(older, (now - 600, now - 600))
        os.utime(newer, (now, now))

        seen: list = []
        provider.updated.connect(seen.append)
        provider._poll()
        items = provider.payload()["items"]
        assert len(items) == 2, items
        assert items[0]["provider"] == "Codex"
        assert items[0]["label"] == "5h" and items[1]["label"] == "Settimana"
        assert items[0]["percent"] == 42.0 and items[1]["percent"] == 12.5
        assert items[0]["detail"] == "piano plus"
        assert items[0]["tone"] == "ok" and items[1]["tone"] == "ok"
        base = datetime.fromisoformat("2026-12-02T10:00:00+00:00")
        assert items[0]["reset_at"] == int(base.timestamp()) + 3600
        assert items[1]["reset_at"] == int(base.timestamp()) + 86400
        assert provider.payload()["at"] > 0
        assert seen[-1]["items"] == items
        print("codex rate limits, newest file, reset epochs ok")

        corrupt = sessions / "zzz-corrupt.jsonl"
        _write(corrupt, "{not json\n")
        os.utime(corrupt, (now + 10, now + 10))
        provider._poll()
        count = len(seen)
        with patch.object(QuotasProvider, "_codex_file_rows",
                          wraps=provider._codex_file_rows) as parser:
            provider._poll()
            provider._poll()
        assert parser.call_count == 0, "cached mtimes/sizes must skip parsing"
        assert provider.payload()["items"] == items
        assert len(seen) == count, "unchanged quotas must not re-emit"
        print("corrupt json, cache and change-only emit ok")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home = root / "home"
        _write(home / ".claude" / "projects" / "demo" / "session.jsonl", json.dumps({
            "type": "assistant",
            "message": {
                "model": "claude-test",
                "usage": {
                    "input_tokens": 1000,
                    "cache_read_input_tokens": 2000,
                    "cache_creation_input_tokens": 999,
                    "output_tokens": 500,
                },
            },
        }) + "\n" + json.dumps({
            "type": "assistant",
            "isSidechain": True,
            "message": {
                "model": "claude-test",
                "usage": {"input_tokens": 9000, "output_tokens": 9000},
            },
        }) + "\n")
        _write(home / ".claude" / "stats-cache.json", json.dumps({
            "modelUsage": {"claude-test": {"contextWindow": 10000}},
        }))
        provider = QuotasProvider({}, home=home, codex_home=root / "codex",
                                  cursor_db=root / "missing.vscdb")
        provider._poll()
        items = provider.payload()["items"]
        assert len(items) == 1, items
        assert items[0]["provider"] == "Claude"
        assert items[0]["label"] == "contesto"
        assert items[0]["percent"] == 45.0, items[0]
        assert items[0]["detail"] == "4.5k / 10k token"
        assert items[0]["reset_at"] is None and items[0]["tone"] == "ok"
        print("claude context includes cache-creation tokens ok")

        (home / ".claude" / "stats-cache.json").unlink()
        provider = QuotasProvider({}, home=home, codex_home=root / "codex",
                                  cursor_db=root / "missing.vscdb")
        provider._poll()
        item = provider.payload()["items"][0]
        assert item["percent"] is None
        assert item["detail"] == "4.5k token di contesto"
        print("claude without a limit does not invent one ok")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home = root / "home"
        _write(home / ".claude" / "stats-cache.json", json.dumps({
            "dailyModelTokens": [{
                "date": date.today().isoformat(),
                "tokensByModel": {"claude-test": 1234},
            }],
        }))
        provider = QuotasProvider({}, home=home, codex_home=root / "codex",
                                  cursor_db=root / "missing.vscdb")
        provider._poll()
        item = provider.payload()["items"][0]
        assert item["label"] == "token oggi" and item["percent"] is None
        assert item["detail"] == "1.2k token"
        print("claude daily token fallback ok")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home = root / "home"
        _write(home / ".claude.json", json.dumps({
            "projects": {"p": {
                "lastStartTime": 10,
                "lastTotalInputTokens": 100,
                "lastTotalOutputTokens": 50,
            }},
        }))
        provider = QuotasProvider({}, home=home, codex_home=root / "codex",
                                  cursor_db=root / "missing.vscdb")
        provider._poll()
        item = provider.payload()["items"][0]
        assert item["label"] == "token sessione"
        assert item["detail"] == "150 token"
        print("claude json fallback ok")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home = root / "home"
        _write(home / ".claude" / "projects" / "x" / "bad.jsonl", "{bad\n")
        _write(home / ".claude" / "stats-cache.json", "{bad")
        _write(home / ".claude.json", "[]")
        provider = _provider(root)
        provider._poll()
        assert provider.payload()["items"] == []
        print("corrupt claude files tolerated ok")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home = root / "home"
        home.mkdir()
        db = home / "state.vscdb"
        connection = sqlite3.connect(db)
        connection.execute("CREATE TABLE ItemTable (key TEXT, value TEXT)")
        connection.execute(
            "INSERT INTO ItemTable VALUES (?, ?)",
            ("usage/quota", json.dumps({
                "used": 25,
                "limit": 100,
                "resetAt": int(time.time()) + 3600,
                "planType": "pro",
            })),
        )
        connection.execute("INSERT INTO ItemTable VALUES (?, ?)",
                           ("unrelated/key", "not json"))
        connection.commit()
        connection.close()
        provider = QuotasProvider({}, home=home, codex_home=root / "codex",
                                  cursor_db=db)
        provider._poll()
        items = provider.payload()["items"]
        assert len(items) == 1, items
        assert items[0]["provider"] == "Cursor"
        assert items[0]["label"] == "quota"
        assert items[0]["percent"] == 25.0
        assert items[0]["detail"].startswith("25 / 100")
        assert items[0]["reset_at"] is not None
        print("cursor sqlite usage ok")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        provider = _provider(root)
        seen = []
        provider.updated.connect(seen.append)
        provider._poll()
        assert provider.payload()["items"] == []
        assert provider.payload()["at"] > 0 and len(seen) == 1
        provider._poll()
        assert len(seen) == 1
        print("missing directories ok")

    rows = [{"provider": "P", "label": f"L{i}", "percent": i * 15,
             "detail": "", "reset_at": None} for i in range(8)]
    out = _finalize(rows)
    assert len(out) == MAX_ROWS == 6
    assert [item["label"] for item in out] == [f"L{i}" for i in range(6)]
    assert out[4]["tone"] == "ok" and out[5]["tone"] == "warn"
    assert len(_finalize(rows[:2] + rows[:2])) == 2, "dedupe by provider/label"
    crit = _finalize([{"provider": "P", "label": "L", "percent": 150,
                       "tone": "bogus"}])
    assert crit[0]["percent"] == 100.0 and crit[0]["tone"] == "crit"
    assert _epoch(1768464000000000) == 1768464000
    assert _epoch(10 ** 18) == 1_000_000_000
    assert _epoch("1768464000") == 1768464000
    assert _epoch(float("inf")) is None
    bad_reset = _finalize([{"provider": "P", "label": "L",
                            "reset_at": float("inf")}])
    assert bad_reset[0]["reset_at"] is None, bad_reset
    print("dedupe, cap, tones, clamping and epoch normalization ok")

    with tempfile.TemporaryDirectory() as tmp:
        provider = _provider(Path(tmp))
        provider.set_logger(lambda *args: None)
        provider.start()
        assert provider._thread is not None
        provider.stop()
        assert provider._thread is None
        provider.start()
        assert provider._thread is not None and provider._thread.is_alive()
        provider.stop()
        print("thread lifecycle and restart ok")

    print("quotas check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
