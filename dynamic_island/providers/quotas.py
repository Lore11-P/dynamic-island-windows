"""Local quotas and usage for AI coding tools.

Only numbers and metadata are read; message content is never stored or logged.
OpenCode is intentionally absent: the Hub already has its own provider.
"""
from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ..i18n import t

MAX_ROWS = 6
MAX_CODEX_FILES = 24
MAX_CLAUDE_FILES = 8
# shortcut: only the last 2 MB of a session is parsed; older quota events are stale.
TAIL_BYTES = 2_000_000
TONE_WARN = 70.0
TONE_CRIT = 90.0

_CURSOR_WORDS = ("usage", "quota", "limit", "credit")


def _tone(percent: float | None) -> str:
    if percent is None:
        return "ok"
    if percent >= TONE_CRIT:
        return "crit"
    if percent >= TONE_WARN:
        return "warn"
    return "ok"


def _num(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _percent(value) -> float | None:
    number = _num(value)
    if number is None:
        return None
    return max(0.0, min(100.0, number))


def _first_number(mapping: dict, keys: tuple[str, ...]) -> float | None:
    for key in keys:
        number = _num(mapping.get(key))
        if number is not None:
            return number
    return None


def _epoch(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            number = float(text)
        except ValueError:
            text = text.replace("Z", "+00:00")
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError:
                return None
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
    else:
        return None
    if not math.isfinite(number):
        return None
    while number > 1e11:
        number /= 1000.0
    return number if number > 0 else None


def _compact(value: float) -> str:
    number = max(0.0, float(value))
    for limit, suffix in ((1e9, "G"), (1e6, "M"), (1e3, "k")):
        if number >= limit:
            text = f"{number / limit:.1f}".rstrip("0").rstrip(".")
            return f"{text}{suffix}"
    return str(int(number))


def _plan_text(plan: str) -> str:
    return t("piano {plan}").format(plan=plan)


def _find(obj, key: str, depth: int = 0):
    """First value named key in a small JSON tree, without touching strings."""
    if depth > 4:
        return None
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for value in obj.values():
            found = _find(value, key, depth + 1)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for value in obj[:20]:
            found = _find(value, key, depth + 1)
            if found is not None:
                return found
    return None


def _tail_lines(path: Path) -> list[bytes]:
    try:
        with path.open("rb") as handle:
            size = handle.seek(0, 2)
            start = max(0, size - TAIL_BYTES)
            handle.seek(start)
            data = handle.read()
    except OSError:
        return []
    lines = data.splitlines()
    if start > 0 and lines:
        lines = lines[1:]
    return lines


def _recent_files(root: Path, limit: int) -> list[tuple[int, int, Path]]:
    if not root.is_dir():
        return []
    try:
        paths = list(root.rglob("*.jsonl"))
    except OSError:
        return []
    found: list[tuple[int, int, Path]] = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size > 0:
            found.append((stat.st_mtime_ns, stat.st_size, path))
    found.sort(key=lambda item: item[0], reverse=True)
    return found[:limit]


def _prune(cache: dict, found: list[tuple[int, int, Path]]) -> None:
    keep = {str(item[2]) for item in found}
    for key in list(cache):
        if key not in keep:
            cache.pop(key, None)


def _window_label(minutes: float | None) -> str:
    if not minutes or minutes <= 0:
        return ""
    if 270 <= minutes <= 330:
        return "5h"
    if 10079 <= minutes <= 10081:
        return t("Settimana")
    if minutes % (24 * 60) == 0:
        return f"{int(minutes // (24 * 60))} {t('g')}"
    if minutes % 60 == 0:
        return f"{int(minutes // 60)} h"
    return f"{int(minutes)} min"


def _finalize(rows: list[dict]) -> list[dict]:
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        provider = str(raw.get("provider") or "").strip()
        label = str(raw.get("label") or "").strip()
        if not provider or not label:
            continue
        key = (provider.lower(), label.lower())
        if key in seen:
            continue
        seen.add(key)
        percent = _percent(raw.get("percent"))
        tone = raw.get("tone")
        if tone not in ("ok", "warn", "crit"):
            tone = _tone(percent)
        reset_at = _epoch(raw.get("reset_at"))
        out.append({
            "provider": provider,
            "label": label,
            "percent": round(percent, 1) if percent is not None else None,
            "detail": str(raw.get("detail") or ""),
            "reset_at": int(reset_at) if reset_at is not None else None,
            "tone": tone,
        })
        if len(out) >= MAX_ROWS:
            break
    return out


class QuotasProvider(QObject):
    """Aggregates locally available quotas without network or message text."""

    updated = Signal(object)

    def __init__(self, cfg: dict | None = None, home: Path | str | None = None,
                 codex_home: Path | str | None = None,
                 cursor_db: Path | str | None = None):
        super().__init__()
        self._cfg = cfg or {}
        try:
            interval = float(self._cfg.get("quotas_poll_ms", 60000)) / 1000.0
        except (TypeError, ValueError):
            interval = 60.0
        self._interval = max(5.0, interval)
        self._home = Path(home) if home is not None else Path.home()
        if codex_home is not None:
            self._codex_home = Path(codex_home)
        else:
            self._codex_home = self._home / ".codex"
        self._cursor_db = Path(cursor_db) if cursor_db is not None else None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._log = lambda *a: None
        self._codex_cache: dict[str, tuple[tuple[int, int], list[dict]]] = {}
        self._claude_cache: dict[str, tuple[tuple[int, int], tuple | None]] = {}
        self._json_cache: dict[str, tuple[tuple[int, int], dict | None]] = {}
        self._signature: tuple | None = None
        self._payload: dict = {"items": [], "at": 0.0}

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="quotas", daemon=True)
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
                self._log(f"quotas error: {type(exc).__name__}")
            self._stop.wait(self._interval)

    def _poll(self) -> None:
        rows: list[dict] = []
        for source in (self._codex_rows, self._claude_rows, self._cursor_rows):
            try:
                rows.extend(source())
            except Exception as exc:
                self._log(f"quotas {source.__name__}: {type(exc).__name__}")
        items = _finalize(rows)
        payload = {"items": items, "at": time.time()}
        self._payload = payload
        signature = tuple(
            (item["provider"], item["label"], item["percent"],
             item["detail"], item["reset_at"], item["tone"])
            for item in items)
        if signature == self._signature:
            return
        self._signature = signature
        self.updated.emit(payload)

    # ------------------------------------------------------------- Codex
    def _codex_rows(self) -> list[dict]:
        root = self._codex_home / "sessions"
        found = _recent_files(root, MAX_CODEX_FILES)
        if not found:
            self._codex_cache.clear()
            return []
        _prune(self._codex_cache, found)
        for mtime, size, path in found:
            signature = (mtime, size)
            key = str(path)
            cached = self._codex_cache.get(key)
            if cached and cached[0] == signature:
                rows = cached[1]
            else:
                rows = self._codex_file_rows(path)
                self._codex_cache[key] = (signature, rows)
            if rows:
                return rows
        return []

    def _codex_file_rows(self, path: Path) -> list[dict]:
        lines = _tail_lines(path)
        for raw in reversed(lines):
            if b"rate_limits" not in raw and b"rateLimits" not in raw:
                continue
            try:
                record = json.loads(raw.decode("utf-8", "replace"))
            except (ValueError, UnicodeError):
                continue
            if not isinstance(record, dict):
                continue
            rate = _find(record, "rate_limits")
            if not isinstance(rate, dict):
                rate = _find(record, "rateLimits")
            if not isinstance(rate, dict):
                continue
            plan = _find(record, "plan_type") or _find(record, "planType")
            plan = plan.strip()[:40] if isinstance(plan, str) else ""
            base = _epoch(record.get("timestamp"))
            if base is None:
                try:
                    base = path.stat().st_mtime
                except OSError:
                    base = None
            rows: list[dict] = []
            for name in ("primary", "secondary"):
                row = self._codex_window(name, rate.get(name), plan, base)
                if row:
                    rows.append(row)
            if rows:
                return rows
        return []

    @staticmethod
    def _codex_window(name: str, data, plan: str, base: float | None) -> dict | None:
        if not isinstance(data, dict):
            return None
        percent = _percent(data.get("used_percent", data.get("usedPercent")))
        if percent is None:
            return None
        minutes = _num(data.get("window_minutes", data.get("windowMinutes")))
        label = _window_label(minutes)
        if not label:
            label = "5h" if name == "primary" else t("Settimana")
        reset_at = _epoch(data.get("resets_at", data.get("resetsAt")))
        if reset_at is None:
            seconds = _num(data.get("resets_in_seconds", data.get("resetsInSeconds")))
            if seconds is not None and seconds >= 0 and base is not None:
                reset_at = base + seconds
        return {
            "provider": "Codex",
            "label": label,
            "percent": percent,
            "detail": _plan_text(plan) if plan else "",
            "reset_at": reset_at,
            "tone": _tone(percent),
        }

    # ------------------------------------------------------------ Claude
    def _claude_rows(self) -> list[dict]:
        usage = self._claude_latest()
        if usage is not None:
            used, model, session_limit = usage
            limit = session_limit or self._claude_limit(model)
            percent = round(used * 100.0 / limit, 1) if limit and limit > 0 else None
            detail = (f"{_compact(used)} / {_compact(limit)} token" if limit
                      else f"{_compact(used)} {t('token di contesto')}")
            return [{
                "provider": "Claude",
                "label": t("contesto"),
                "percent": percent,
                "detail": detail,
                "reset_at": None,
                "tone": _tone(percent),
            }]
        total = self._claude_today_tokens()
        label = t("token oggi")
        if total is None:
            total = self._claude_json_total()
            label = t("token sessione")
        if total:
            return [{
                "provider": "Claude",
                "label": label,
                "percent": None,
                "detail": f"{_compact(total)} token",
                "reset_at": None,
                "tone": "ok",
            }]
        return []

    def _claude_latest(self) -> tuple[int, str, float | None] | None:
        root = self._home / ".claude" / "projects"
        found = _recent_files(root, MAX_CLAUDE_FILES)
        if not found:
            self._claude_cache.clear()
            return None
        _prune(self._claude_cache, found)
        for mtime, size, path in found:
            signature = (mtime, size)
            key = str(path)
            cached = self._claude_cache.get(key)
            if cached and cached[0] == signature:
                usage = cached[1]
            else:
                usage = self._claude_file_usage(path)
                self._claude_cache[key] = (signature, usage)
            if usage is not None:
                return usage
        return None

    @staticmethod
    def _claude_file_usage(path: Path) -> tuple[int, str, float | None] | None:
        for raw in reversed(_tail_lines(path)):
            try:
                record = json.loads(raw.decode("utf-8", "replace"))
            except (ValueError, UnicodeError):
                continue
            if not isinstance(record, dict) or record.get("type") != "assistant":
                continue
            if record.get("isSidechain"):
                continue
            message = record.get("message")
            if not isinstance(message, dict):
                continue
            usage = message.get("usage")
            if not isinstance(usage, dict):
                continue
            keys = ("input_tokens", "cache_read_input_tokens",
                    "cache_creation_input_tokens", "output_tokens")
            if not any(key in usage for key in keys):
                continue
            used = sum(int(_num(usage.get(key)) or 0) for key in keys)
            model = message.get("model")
            model = model if isinstance(model, str) else ""
            limit = None
            for container in (usage, message, record):
                limit = _first_number(container, (
                    "context_window", "contextWindow", "model_context_window",
                    "contextLimit", "context_limit"))
                if limit is not None and limit > 0:
                    break
            return used, model, limit
        return None

    def _claude_limit(self, model: str) -> float | None:
        stats = self._read_json(self._home / ".claude" / "stats-cache.json")
        if stats:
            limit = self._model_limit(stats.get("modelUsage") or
                                      stats.get("model_usage"), model)
            if limit:
                return limit
        claude_json = self._read_json(self._home / ".claude.json")
        if claude_json:
            limit = self._model_limit(claude_json.get("modelUsage"), model)
            if limit:
                return limit
            projects = claude_json.get("projects")
            if isinstance(projects, dict):
                values = [entry for entry in projects.values() if isinstance(entry, dict)]
                values.sort(key=lambda entry: _num(entry.get("lastStartTime")) or 0,
                            reverse=True)
                for entry in values:
                    limit = self._model_limit(entry.get("lastModelUsage"), model)
                    if limit:
                        return limit
        return None

    @staticmethod
    def _model_limit(mapping, model: str) -> float | None:
        if not isinstance(mapping, dict):
            return None
        entry = mapping.get(model)
        if not isinstance(entry, dict) and model:
            for key, value in mapping.items():
                if (isinstance(key, str) and isinstance(value, dict)
                        and (key.startswith(model) or model.startswith(key))):
                    entry = value
                    break
        if not isinstance(entry, dict):
            return None
        return _first_number(entry, (
            "contextWindow", "context_window", "contextLimit", "context_limit"))

    def _claude_today_tokens(self) -> int | None:
        stats = self._read_json(self._home / ".claude" / "stats-cache.json")
        if not stats:
            return None
        entries = stats.get("dailyModelTokens")
        if not isinstance(entries, list):
            return None
        today = date.today().isoformat()
        for entry in reversed(entries):
            if not isinstance(entry, dict) or entry.get("date") != today:
                continue
            tokens = entry.get("tokensByModel")
            if not isinstance(tokens, dict):
                continue
            total = sum(int(_num(value) or 0) for value in tokens.values()
                        if _num(value) is not None)
            if total > 0:
                return total
        return None

    def _claude_json_total(self) -> int | None:
        data = self._read_json(self._home / ".claude.json")
        if not data:
            return None
        projects = data.get("projects")
        if not isinstance(projects, dict):
            return None
        best_total = None
        best_start = float("-inf")
        for entry in projects.values():
            if not isinstance(entry, dict):
                continue
            total = 0
            for key in ("lastTotalInputTokens", "lastTotalOutputTokens",
                        "lastTotalCacheReadInputTokens",
                        "lastTotalCacheCreationInputTokens"):
                total += int(_num(entry.get(key)) or 0)
            if total <= 0:
                continue
            start = _num(entry.get("lastStartTime")) or 0
            if best_total is None or start >= best_start:
                best_total = total
                best_start = start
        return best_total

    # ------------------------------------------------------------ Cursor
    def _cursor_rows(self) -> list[dict]:
        for path in self._cursor_paths():
            if not path.is_file():
                continue
            rows = self._cursor_file_rows(path)
            if rows:
                return rows
        return []

    def _cursor_paths(self) -> list[Path]:
        if self._cursor_db is not None:
            return [self._cursor_db]
        home = self._home
        return [
            home / "AppData" / "Roaming" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
            home / ".config" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
            home / "AppData" / "Roaming" / "Cursor - Insiders" / "User" / "globalStorage" / "state.vscdb",
            home / ".config" / "Cursor - Insiders" / "User" / "globalStorage" / "state.vscdb",
        ]

    @staticmethod
    def _cursor_file_rows(path: Path) -> list[dict]:
        rows: list[dict] = []
        try:
            connection = sqlite3.connect(
                f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2)
        except sqlite3.Error:
            return rows
        try:
            for table in ("ItemTable", "cursorDiskKV"):
                exists = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (table,)).fetchone()
                if not exists:
                    continue
                query = (f"SELECT key, value FROM {table} WHERE "
                         + " OR ".join("lower(key) LIKE ?" for _ in _CURSOR_WORDS))
                params = tuple(f"%{word}%" for word in _CURSOR_WORDS)
                try:
                    entries = connection.execute(query, params).fetchall()
                except sqlite3.Error:
                    continue
                for key, value in entries:
                    row = QuotasProvider._cursor_row(key, value)
                    if row:
                        rows.append(row)
        except sqlite3.Error:
            return rows
        finally:
            connection.close()
        return rows

    @staticmethod
    def _cursor_row(key, value) -> dict | None:
        key_text = key.decode("utf-8", "replace") if isinstance(key, bytes) else str(key)
        if not any(word in key_text.lower() for word in _CURSOR_WORDS):
            return None
        try:
            record = json.loads(
                value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value))
        except (ValueError, TypeError, UnicodeError):
            return None
        if not isinstance(record, dict):
            return None
        source = record
        for name in ("quota", "usage", "limits", "rateLimits"):
            nested = record.get(name)
            if isinstance(nested, dict):
                source = nested
                break
        percent = _first_number(source, (
            "usedPercent", "used_percent", "percent", "usagePercent",
            "usage_percent", "quotaPercent"))
        used = _first_number(source, (
            "used", "usedTokens", "tokensUsed", "usageTokens", "count",
            "numRequests"))
        limit = _first_number(source, (
            "limit", "total", "max", "quota", "tokenLimit",
            "maxRequestUsage"))
        if percent is None:
            if used is None or not limit or limit <= 0:
                return None
            percent = used * 100.0 / limit
        reset_at = None
        for name in ("resetAt", "resetsAt", "reset_at", "resets_at"):
            reset_at = _epoch(source.get(name))
            if reset_at is not None:
                break
        detail = ""
        if used is not None and limit:
            detail = f"{_compact(used)} / {_compact(limit)}"
        elif used is not None:
            detail = f"{_compact(used)} {t('usati')}"
        plan = source.get("planType") or source.get("plan")
        if isinstance(plan, str) and plan.strip():
            plan_text = _plan_text(plan.strip()[:30])
            detail = f"{detail} \u00b7 {plan_text}" if detail else plan_text
        label = key_text.rsplit("/", 1)[-1].rsplit(".", 1)[-1].replace("_", " ")
        return {
            "provider": "Cursor",
            "label": label[:24] or "quota",
            "percent": percent,
            "detail": detail,
            "reset_at": reset_at,
            "tone": _tone(_percent(percent)),
        }

    # ------------------------------------------------------------- cache
    def _read_json(self, path: Path) -> dict | None:
        try:
            stat = path.stat()
        except OSError:
            return None
        signature = (stat.st_mtime_ns, stat.st_size)
        key = str(path)
        cached = self._json_cache.get(key)
        if cached and cached[0] == signature:
            return cached[1]
        data = None
        try:
            parsed = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(parsed, dict):
                data = parsed
        except (OSError, ValueError, TypeError):
            data = None
        self._json_cache[key] = (signature, data)
        return data
