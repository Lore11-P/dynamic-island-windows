from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

DB_PATH = os.environ.get(
    "OPENCODE_DB", os.path.expanduser("~/.local/share/opencode/opencode.db")
)
LOG_DIR = os.environ.get(
    "OPENCODE_LOG_DIR", os.path.expanduser("~/.local/share/opencode/log")
)
MODELS_JSON = os.environ.get(
    "OPENCODE_MODELS_JSON", os.path.expanduser("~/.cache/opencode/models.json")
)

MAX_SESSIONS = 12
PARTS_PER_SESSION = 8
STALE_TOOL_MS = 15 * 60 * 1000
OPEN_MSG_MS = 5 * 60 * 1000
LOG_ACTIVE_MS = 90 * 1000
END_KINDS = {"cancel", "exiting loop"}
LOG_TAIL_BYTES = 96 * 1024

_MODEL_NAMES = None
_LOG_LAST = (0.0, {})


def _ms_to_iso(ms):
    if ms is None:
        return None
    try:
        return _dt.datetime.fromtimestamp(ms / 1000.0).astimezone().isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


def _rel(ms, now_ms):
    if ms is None:
        return None
    s = max(0, int((now_ms - ms) / 1000))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h"
    return f"{s // 86400}d"


def _clip(text, limit=72):
    if not isinstance(text, str):
        return ""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "\u2026"


def _first_line(text, limit=72):
    if not isinstance(text, str):
        return ""
    skip = {"@'", '@"', "'@", '"@', "{", "}", "(", ")"}
    for line in text.splitlines():
        line = line.strip()
        if line and line not in skip:
            return _clip(line, limit)
    return ""


def _load_model_names():
    global _MODEL_NAMES
    if _MODEL_NAMES is not None:
        return _MODEL_NAMES
    names = {}
    try:
        with open(MODELS_JSON, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for provider, pdata in data.items():
            models = (pdata or {}).get("models") or {}
            for mid, m in models.items():
                name = (m or {}).get("name")
                if name:
                    names[(provider, mid)] = name
                    names.setdefault((None, mid), name)
    except Exception:
        pass
    _MODEL_NAMES = names
    return names


def _prettify_model(mid):
    if not mid:
        return "unknown"
    parts = re.split(r"[-_]", mid)
    return " ".join(p if p[:1].isdigit() else p[:1].upper() + p[1:] for p in parts)


def _model_name(session_model, fallback_mid=None, provider=None):
    provider = provider or (session_model or {}).get("providerID")
    mid = (session_model or {}).get("id") or fallback_mid
    if not mid:
        return "unknown"
    names = _load_model_names()
    return names.get((provider, mid)) or names.get((None, mid)) or _prettify_model(mid)


def _opencode_process_count():
    from .. import platform
    if not platform.IS_WINDOWS:
        try:
            import psutil
            return sum(
                1 for proc in psutil.process_iter(["name"])
                if "opencode" in (proc.info.get("name") or "").lower()
            )
        except Exception:
            return None
    try:
        import ctypes
        from ctypes import wintypes

        TH32CS_SNAPPROCESS = 0x2

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        kernel32 = ctypes.windll.kernel32
        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap in (0, -1, 0xFFFFFFFF):
            return None
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        count = 0
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            exe = (entry.szExeFile or "").lower()
            if exe == "opencode.exe":
                count += 1
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        kernel32.CloseHandle(snap)
        return count
    except Exception:
        return None


_TS_RE = re.compile(r"timestamp=(\S+)")
_SID_RE = re.compile(r"session\.id=(ses_[A-Za-z0-9]+)")
_MSG_RE = re.compile(r"message=(?:\"([^\"]+)\"|(\S+))")


def _log_signals():
    global _LOG_LAST
    path = os.path.join(LOG_DIR, "opencode.log")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    if _LOG_LAST[0] == mtime:
        return _LOG_LAST[1]
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            fh.seek(max(0, size - LOG_TAIL_BYTES))
            raw = fh.read()
    except OSError:
        return {}
    text = raw.decode("utf-8", "ignore")
    lines = text.splitlines()[1:]
    out = {}
    for line in lines:
        m = _TS_RE.search(line)
        if not m:
            continue
        try:
            ts = _dt.datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp() * 1000
        except ValueError:
            continue
        sid_m = _SID_RE.search(line)
        if not sid_m:
            continue
        sid = sid_m.group(1)
        kind_m = _MSG_RE.search(line)
        kind = (kind_m.group(1) or kind_m.group(2)) if kind_m else ""
        prev = out.get(sid)
        if prev is None or ts >= prev[0]:
            out[sid] = (int(ts), kind)
    _LOG_LAST = (mtime, out)
    return out


def _connect_readonly():
    uri = Path(DB_PATH).as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=2.0)
    con.execute("PRAGMA query_only=1")
    con.execute("PRAGMA busy_timeout=2000")
    return con


_SESSION_SQL = """
SELECT id, parent_id, title, directory, agent, model, time_created, time_updated,
       time_compacting, time_archived
FROM session_v2
WHERE time_archived IS NULL
ORDER BY time_updated DESC
LIMIT ?
"""

_PART_SQL = """
-- OpenCode V2 stores tool/text/reasoning items inside session_message.data.content;
-- the legacy `part` table is no longer written.
SELECT COALESCE(json_extract(c.value, '$.id'), m.id || ':' || c.key),
       m.id, m.time_updated,
       json_extract(c.value, '$.type'),
       json_extract(c.value, '$.name'),
       json_extract(c.value, '$.state.status'),
       json_extract(c.value, '$.state.input'),
       COALESCE(json_extract(c.value, '$.time.created'),
                json_extract(c.value, '$.time.ran'),
                m.time_updated),
       json_extract(c.value, '$.state.error')
FROM session_message AS m, json_each(m.data, '$.content') AS c
WHERE m.session_id = ? AND m.type = 'assistant'
  AND json_valid(m.data)
  AND json_extract(c.value, '$.type') IN ('tool', 'reasoning', 'text')
ORDER BY m.time_updated DESC, c.key DESC
LIMIT ?
"""

_MSG_SQL = """
SELECT id, time_updated, type,
       json_extract(data, '$.time.completed'),
       json_extract(data, '$.model.id'),
       json_extract(data, '$.model.providerID')
FROM session_message
WHERE session_id = ? AND type IN ('user', 'assistant')
ORDER BY time_updated DESC
LIMIT 4
"""

_TODO_SQL = "SELECT content, status, priority, position FROM todo WHERE session_id = ? ORDER BY position"

_VERBS = {
    "read": "reading",
    "edit": "editing",
    "write": "writing",
    "grep": "searching",
    "glob": "finding",
    "list": "listing",
    "task": "delegating",
    "webfetch": "fetching",
    "websearch": "searching web",
    "todowrite": "updating todos",
    "patch": "patching",
    "multiedit": "editing",
}


def _tool_summary(tool, inp):
    if not isinstance(inp, dict):
        return ""
    if tool == "bash" and isinstance(inp.get("command"), str):
        return _first_line(inp["command"])
    for key in ("filePath", "path", "pattern", "url", "query", "description",
                "prompt", "name", "command"):
        val = inp.get(key)
        if isinstance(val, str) and val.strip():
            return _clip(val)
    for val in inp.values():
        if isinstance(val, str) and val.strip():
            return _clip(val)
    return ""


def _tool_activity(tool, inp):
    name = tool or "tool"
    summary = _tool_summary(tool, inp)
    if name == "bash":
        base = "running bash"
        return f"{base}: {summary}" if summary else base
    verb = _VERBS.get(name)
    if verb:
        return f"{verb} {summary}".strip()
    base = f"running {name}"
    return f"{base}: {summary}" if summary else base


def _part_activity(ptype, tool, inp, reason=None):
    if ptype == "tool":
        return _tool_activity(tool, inp)
    if ptype == "reasoning":
        return "thinking"
    if ptype == "text":
        return "writing response"
    if ptype == "step-start":
        return "thinking"
    if ptype == "step-finish":
        return "finishing response" if reason == "stop" else "thinking"
    if ptype == "compaction":
        return "compacting context"
    return "working"


def _tool_is_live(part, now_ms, log_ts, log_kind):
    if part["type"] != "tool" or part["status"] not in ("running", "pending"):
        return False
    if now_ms - part["time_updated"] >= STALE_TOOL_MS:
        return False
    if log_kind in END_KINDS and log_ts > part["time_updated"]:
        return False
    return True


def _row_parts(con, sid):
    out = []
    for row in con.execute(_PART_SQL, (sid, PARTS_PER_SESSION)):
        (pid, mid, upd, ptype, tool, status, inp, t_start, reason) = row
        parsed = None
        if inp:
            try:
                parsed = json.loads(inp)
            except (TypeError, ValueError):
                parsed = {}
        out.append({
            "id": pid, "message_id": mid, "time_updated": upd, "type": ptype,
            "tool": tool, "status": status, "input": parsed or {},
            "time_start": t_start, "reason": reason,
        })
    return out


def _row_messages(con, sid):
    out = []
    for mid, upd, role, completed, model_id, provider in con.execute(_MSG_SQL, (sid,)):
        out.append({"id": mid, "time_updated": upd, "role": role,
                    "completed": completed, "model_id": model_id,
                    "provider": provider})
    return out


def _row_todos(con, sid):
    rows = con.execute(_TODO_SQL, (sid,)).fetchall()
    current, done, total = None, 0, 0
    for content, status, priority, position in rows:
        if status == "cancelled":
            continue
        total += 1
        if status == "completed":
            done += 1
        elif status == "in_progress" and current is None:
            current = content
    return current, done, total


def snapshot(limit=MAX_SESSIONS):
    t0 = time.perf_counter()
    now_ms = int(time.time() * 1000)
    proc_count = _opencode_process_count()
    log_sig = _log_signals()

    con = _connect_readonly()
    try:
        ses_rows = con.execute(_SESSION_SQL, (limit,)).fetchall()
        items = []
        for (sid, parent_id, title, directory, agent, model_json, t_created,
             t_updated, t_compacting, _arch) in ses_rows:
            try:
                model_obj = json.loads(model_json) if model_json else {}
            except (TypeError, ValueError):
                model_obj = {}

            parts = _row_parts(con, sid)
            msgs = _row_messages(con, sid)
            cur_todo, done, total = _row_todos(con, sid)

            last_msg = msgs[0] if msgs else None
            open_assistant = None
            for m in msgs:
                if m["role"] == "assistant":
                    open_assistant = m
                    break
            if open_assistant and open_assistant["completed"] is not None:
                open_assistant = None

            log_ts, log_kind = log_sig.get(sid, (0, ""))
            running = [p for p in parts if _tool_is_live(p, now_ms, log_ts, log_kind)]
            running.sort(key=lambda p: p["time_updated"], reverse=True)

            last_tool = next((p for p in parts if p["type"] == "tool"), None)
            last_part = parts[0] if parts else None

            log_live = now_ms - log_ts < LOG_ACTIVE_MS and log_kind not in END_KINDS
            has_open_msg = bool(
                open_assistant
                and now_ms - open_assistant["time_updated"] < OPEN_MSG_MS
                and not (log_kind in END_KINDS and log_ts > open_assistant["time_updated"])
            )
            compacting = t_compacting is not None and now_ms - t_compacting < STALE_TOOL_MS

            activity_ts = max(
                [p["time_updated"] for p in parts]
                + [m["time_updated"] for m in msgs]
                + [t_updated or 0, log_ts or 0]
            )

            active = bool(running or has_open_msg or log_live or compacting)
            if proc_count == 0 and now_ms - activity_ts > 30_000:
                active = False
                running = []

            if running:
                act_part = running[0]
                activity = _tool_activity(act_part["tool"], act_part["input"])
                if len(running) > 1:
                    activity += f" (+{len(running) - 1})"
                tool_name = act_part["tool"]
                tool_input = _tool_summary(act_part["tool"], act_part["input"])
            elif not active:
                activity = "idle"
                if last_part and last_part["type"] == "tool" and last_part["status"] == "error":
                    activity = "idle (last tool failed)"
                tool_name = last_tool["tool"] if last_tool else None
                tool_input = _tool_summary(last_tool["tool"], last_tool["input"]) if last_tool else ""
            elif compacting:
                activity = "compacting context"
                tool_name = last_tool["tool"] if last_tool else None
                tool_input = _tool_summary(last_tool["tool"], last_tool["input"]) if last_tool else ""
            elif has_open_msg:
                if last_part is None:
                    activity = "thinking"
                else:
                    activity = _part_activity(last_part["type"], last_part["tool"],
                                              last_part["input"], last_part["reason"])
                tool_name = last_tool["tool"] if last_tool else None
                tool_input = _tool_summary(last_tool["tool"], last_tool["input"]) if last_tool else ""
            else:
                activity = "thinking" if log_kind in ("stream", "loop", "process") else "working"
                tool_name = last_tool["tool"] if last_tool else None
                tool_input = _tool_summary(last_tool["tool"], last_tool["input"]) if last_tool else ""

            tool_elapsed_s = None
            if running and running[0]["time_start"]:
                tool_elapsed_s = round((now_ms - running[0]["time_start"]) / 1000, 1)

            items.append({
                "id": sid,
                "title": title,
                "directory": directory,
                "agent": agent,
                "model": _model_name(model_obj, last_msg["model_id"] if last_msg else None,
                                     last_msg["provider"] if last_msg else None),
                "model_id": model_obj.get("id") or (last_msg["model_id"] if last_msg else None),
                "last_activity": activity_ts,
                "last_activity_ago": _rel(activity_ts, now_ms),
                "is_active": active,
                "activity": activity,
                "current_todo": cur_todo,
                "todos_done": done,
                "todos_total": total,
                "tool": tool_name,
                "tool_input": tool_input,
                "tool_elapsed_s": tool_elapsed_s,
                "parent_id": parent_id,
                "is_subagent": parent_id is not None,
                "time_created": t_created,
                "compacting": compacting,
            })
    finally:
        con.close()

    changed = True
    while changed:
        changed = False
        for s in items:
            if not s["is_active"]:
                for child in items:
                    if child["is_active"] and child["parent_id"] == s["id"]:
                        s["is_active"] = True
                        s["activity"] = "waiting on subagent"
                        changed = True
                        break

    items.sort(key=lambda s: (s["is_active"], s["last_activity"]), reverse=True)
    return {
        "now_ms": now_ms,
        "took_ms": round((time.perf_counter() - t0) * 1000, 1),
        "opencode_processes": proc_count,
        "sessions": items,
    }


class ActivitiesProvider(QObject):
    updated = Signal(object)

    def __init__(self, cfg: dict):
        super().__init__()
        self._cfg = cfg
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if not os.path.exists(DB_PATH):
            self._log(f"opencode db not found: {DB_PATH}")
            return
        self._thread = threading.Thread(target=self._run, name="opencode", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)

    def _run(self) -> None:
        interval = max(1.0, float(self._cfg.get("agents_poll_ms", 2500)) / 1000.0)
        while not self._stop.wait(interval):
            try:
                snap = snapshot()
                self.updated.emit(snap)
            except Exception as exc:
                self._log(f"opencode snapshot error: {exc}")
