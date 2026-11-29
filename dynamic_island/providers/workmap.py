"""The work map of one OpenCode chat, read from OpenCode's own database.

The island already reads the same store for its agent rows. This module turns
the selected session's messages into the few things the map draws: station
counts, the recent route, the feed, the context ring and the running call.
Labels are names only (tool, path tail, command head, host), never message text.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import QObject, Signal

from .activities import DB_PATH, _connect_readonly, _opencode_process_count
from .external_agents import CLAUDE_HOME, CODEX_HOME, CURSOR_HOME, _content_text, _iso_ms

STATIONS = (
    ("you", "Tu"),
    ("model", "Modello"),
    ("files", "File"),
    ("shell", "Terminale"),
    ("web", "Rete"),
    ("agents", "Agenti"),
    ("skills", "Skill"),
    ("memory", "Memoria"),
)
STATION_IDS = {sid for sid, _ in STATIONS}

FILE_TOOLS = {
    "read", "read_file", "write", "write_file", "edit", "edit_file", "patch",
    "apply_patch", "multiedit", "notebookedit", "notebook_read", "grep", "glob",
    "list", "list_dir", "ls_dir", "grep_search", "codebase_search",
    "search_files", "search_symbols", "view_image", "create_file", "delete_file",
    "reapply", "file_search",
}
SHELL_TOOLS = {
    "bash", "shell", "run_terminal_command", "run_terminal_command_v2",
    "run_command", "terminal", "exec", "exec_command", "local_shell",
    "shell_command", "write_stdin",
}
WEB_TOOLS = {
    "webfetch", "web_fetch", "websearch", "web_search", "execute",
    "experimental_image_generate", "browser",
}
AGENT_TOOLS = {"task", "subagent", "delegate", "spawn_agent"}
SKILL_TOOLS = {"skill", "fetch_rules"}
YOU_TOOLS = {"todowrite", "question", "askuserquestion", "update_plan", "plan"}

NETWORK_CMDS = {
    "curl", "wget", "ssh", "scp", "sftp", "rsync", "gh", "git", "npm", "pnpm",
    "yarn", "npx", "pip", "pip3", "uv", "poetry", "docker", "podman", "winget",
    "choco", "scoop", "invoke-webrequest", "invoke-restmethod", "test-netconnection",
    "test-connection", "ping", "nslookup", "ftp", "telnet",
}
FILE_CMDS = {
    "cat", "type", "head", "tail", "ls", "dir", "grep", "find", "rg", "sed",
    "awk", "mv", "cp", "rm", "del", "copy", "move", "mkdir", "rmdir", "touch",
    "tee", "sort", "uniq", "wc", "stat", "du", "df", "tree", "less", "more",
    "get-content", "set-content", "add-content", "get-childitem", "select-string",
    "remove-item", "copy-item", "move-item", "new-item", "test-path", "resolve-path",
    "get-item", "set-location", "push-location", "pop-location", "out-file",
    "compare-object", "measure-object", "get-filehash",
}
GIT_NETWORK = {"push", "pull", "fetch", "clone", "remote", "ls-remote", "submodule"}

_ASSIGN_RE = re.compile(r"^\s*\$?[\w:]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|\S+)\s*;?\s*")
_SCRIPT_RE = re.compile(r"([\w.-]+\.(?:py|ps1|sh|js|mjs|ts|bat|cmd))\b", re.IGNORECASE)

MAX_TOOL_BLOCKS = 2000
MAX_MESSAGES = 600
RUNNING_MS = 15 * 60 * 1000
SESSIONS = 12

_MODELS = None
_CLAUDE_META: dict[str, tuple] = {}
_CODEX_META: dict[str, tuple] = {}
_MAP_CACHE: dict[str, tuple] = {}


def _load_models():
    global _MODELS
    if _MODELS is not None:
        return _MODELS
    names: dict[tuple, str] = {}
    limits: dict[tuple, int] = {}
    try:
        path = os.path.expanduser("~/.cache/opencode/models.json")
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for provider, pdata in data.items():
            for mid, model in ((pdata or {}).get("models") or {}).items():
                name = (model or {}).get("name")
                limit = ((model or {}).get("limit") or {}).get("context")
                if name:
                    names[(provider, mid)] = name
                    names.setdefault((None, mid), name)
                if limit:
                    limits[(provider, mid)] = int(limit)
                    limits.setdefault((None, mid), int(limit))
    except Exception:
        pass
    _MODELS = (names, limits)
    return _MODELS


def _prettify(mid: str | None) -> str:
    if not mid:
        return "unknown"
    parts = re.split(r"[-_]", mid)
    return " ".join(p if p[:1].isdigit() else p[:1].upper() + p[1:] for p in parts)


def _model_info(model_json, provider=None, mid=None):
    try:
        obj = json.loads(model_json) if isinstance(model_json, str) else {}
    except (TypeError, ValueError):
        obj = {}
    if not isinstance(obj, dict):
        obj = {}
    provider = obj.get("providerID") or provider
    mid = obj.get("id") or mid
    names, limits = _load_models()
    name = names.get((provider, mid)) or names.get((None, mid)) or _prettify(mid)
    limit = limits.get((provider, mid)) or limits.get((None, mid)) or 0
    return {"id": mid or "", "provider": provider or "", "name": name, "limit": limit}


def _clip(text, limit=64) -> str:
    if not isinstance(text, str):
        return ""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "\u2026"


def _tail_path(path) -> str:
    if not isinstance(path, str) or not path.strip():
        return ""
    parts = [p for p in re.split(r"[\\/]+", path.strip()) if p]
    return "/".join(parts[-2:])


def _host(url) -> str:
    if not isinstance(url, str):
        return ""
    try:
        host = urlparse(url if "://" in url else "https://" + url).hostname or ""
    except ValueError:
        host = ""
    return host[4:] if host.startswith("www.") else host


def _command_head(command: str) -> tuple[str, str]:
    first = command.strip().split()[0] if command.strip() else ""
    first = first.strip("\"'&$(").replace("\\", "/").rsplit("/", 1)[-1].lower()
    if first.endswith(".exe"):
        first = first[:-4]
    parts = command.strip().split()
    second = parts[1].strip("\"'").lower() if len(parts) > 1 else ""
    return first, second


def _command_body(command: str) -> str:
    text = command.strip()
    for _ in range(3):
        stripped = _ASSIGN_RE.sub("", text)
        if stripped == text:
            break
        text = stripped
    return text


def _shell_label(command: str) -> str:
    text = _command_body(command)
    if not text:
        return ""
    head = re.split(r"@[\"']|\n|<<", text, maxsplit=1)[0]
    match = _SCRIPT_RE.search(head)
    if match:
        return match.group(1)
    if head != text:
        return "script inline"
    if head.startswith("&"):
        head = head[1:].strip()
    return _clip(head, 64)


def _classify_shell(command: str) -> tuple[str, str]:
    first, second = _command_head(_command_body(command))
    label = _shell_label(command)
    if first == "git" and second in GIT_NETWORK:
        return "web", label
    if first in NETWORK_CMDS:
        return "web", label
    if first in FILE_CMDS:
        return "files", label
    return "shell", label


def _command_text(value) -> str:
    if isinstance(value, list):
        return " ".join(str(part) for part in value)
    if isinstance(value, dict):
        return _command_text(value.get("command") or value.get("cmd") or "")
    return value if isinstance(value, str) else ""


def _path_input(inp: dict) -> str:
    for key in ("file_path", "filePath", "notebook_path", "target_file",
                "relative_workspace_path", "path", "uri", "file"):
        value = inp.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def classify(name: str, tool_input: dict, title: str = "") -> tuple[str, str]:
    """Return (station, label) for one tool call, from its name and input."""
    low = (name or "").lower().replace("_v2", "")
    inp = tool_input if isinstance(tool_input, dict) else {}

    if low in SHELL_TOOLS:
        command = _command_text(inp.get("command") or inp.get("cmd") or "")
        if not command:
            return "shell", _clip(title or low, 48)
        return _classify_shell(command)

    if low == "apply_patch":
        return "files", "patch"

    if low in FILE_TOOLS:
        if low in ("grep", "glob", "list", "list_dir", "ls_dir", "grep_search",
                   "codebase_search", "search_files", "search_symbols", "file_search"):
            return "files", low.replace("_", " ")
        return "files", _tail_path(_path_input(inp)) or low

    if low in AGENT_TOOLS:
        label = (inp.get("description") or inp.get("subagent_type")
                 or inp.get("agent") or "subagente")
        return "agents", _clip(str(label), 48)

    if low in SKILL_TOOLS:
        return "skills", _clip(str(inp.get("name") or inp.get("skill") or "skill"), 48)

    if low in YOU_TOOLS:
        return "you", "piano" if low in ("todowrite", "update_plan", "plan") else "domanda"

    if low in ("webfetch", "web_fetch"):
        return "web", _host(inp.get("url") or inp.get("uri")) or "web fetch"

    if low in ("websearch", "web_search"):
        return "web", "ricerca web"

    if low.startswith("browser"):
        return "web", _clip(low, 48)

    if low in WEB_TOOLS:
        return "web", _clip(title or low, 48)

    if low == "invalid":
        return "shell", "chiamata non valida"

    return "web", _clip(title or low or "tool", 48)


def _status(raw: str | None, start, end, err) -> str:
    value = (raw or "").lower()
    if value in ("running", "pending", "in_progress"):
        return "running"
    if value in ("error", "failed", "failure"):
        return "error"
    if value in ("completed", "done", "success", "ok"):
        return "done"
    if err:
        return "error"
    return "done" if end else "running"


def _elapsed(start, end, now_ms) -> float | None:
    try:
        begin = int(start) if start else 0
        finish = int(end) if end else now_ms
    except (TypeError, ValueError):
        return None
    if not begin:
        return None
    return max(0.0, round((finish - begin) / 1000.0, 1))


def _relative(ms: int, now_ms: int) -> str:
    s = max(0, int((now_ms - ms) / 1000))
    if s < 60:
        return "ora"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h"
    return f"{s // 86400}g"


def _session_rows(con, limit=SESSIONS):
    return con.execute(
        """
        SELECT id, title, directory, agent, model, time_updated, cost
        FROM session_v2
        WHERE time_archived IS NULL AND parent_id IS NULL
        ORDER BY time_updated DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def _session_row(con, sid):
    return con.execute(
        """
        SELECT id, title, directory, agent, model, time_updated, cost
        FROM session_v2
        WHERE id = ? AND time_archived IS NULL
        """,
        (sid,),
    ).fetchone()


def _message_rows(con, sid):
    return con.execute(
        """
        SELECT id, type, seq, time_created, time_updated,
               json_extract(data,'$.model.id'),
               json_extract(data,'$.model.providerID'),
               json_extract(data,'$.time.completed'),
               json_extract(data,'$.tokens.input'),
               json_extract(data,'$.tokens.output'),
               json_extract(data,'$.tokens.reasoning'),
               json_extract(data,'$.tokens.cache.read'),
               json_extract(data,'$.tokens.cache.write'),
               json_extract(data,'$.cost'),
               json_extract(data,'$.outcome')
        FROM session_message
        WHERE session_id = ? AND type IN ('user','assistant')
        ORDER BY seq DESC, time_created DESC
        LIMIT ?
        """,
        (sid, MAX_MESSAGES),
    ).fetchall()


def _tool_blocks(con, sid):
    return con.execute(
        """
        SELECT m.id, m.seq, m.time_created, m.time_updated,
               json_extract(j.value,'$.id'),
               json_extract(j.value,'$.type'),
               json_extract(j.value,'$.name'),
               json_extract(j.value,'$.state.status'),
               json_extract(j.value,'$.state.time.start'),
               json_extract(j.value,'$.state.time.end'),
               substr(json_extract(j.value,'$.state.input.command'),1,240),
               json_extract(j.value,'$.state.input.filePath'),
               json_extract(j.value,'$.state.input.path'),
               json_extract(j.value,'$.state.input.url'),
               json_extract(j.value,'$.state.input.description'),
               json_extract(j.value,'$.state.input.subagent_type'),
               json_extract(j.value,'$.state.input.name'),
               json_extract(j.value,'$.state.title'),
               json_extract(j.value,'$.state.error')
        FROM session_message m, json_each(m.data,'$.content') j
        WHERE m.session_id = ? AND m.type = 'assistant'
        ORDER BY m.seq DESC, m.time_created DESC
        LIMIT ?
        """,
        (sid, MAX_TOOL_BLOCKS),
    ).fetchall()


def _child_rows(con, sid):
    return con.execute(
        """
        SELECT id, title, agent, time_updated
        FROM session_v2
        WHERE parent_id = ? AND time_archived IS NULL
        """,
        (sid,),
    ).fetchall()


def _entries(con, sid, now_ms):
    entries = []
    for (mid, _seq, created, updated, call_id, btype, name, raw_status, start, end,
         command, file_path, path, url, description, subagent_type, input_name,
         title, error) in _tool_blocks(con, sid):
        if btype != "tool" or not name:
            continue
        tool_input = {
            "command": command or "",
            "filePath": file_path or path or "",
            "url": url or "",
            "description": description or "",
            "subagent_type": subagent_type or "",
            "name": input_name or "",
        }
        station, label = classify(name, tool_input, title or "")
        status = _status(raw_status, start, end, error)
        begin = int(start or created or 0)
        finish = int(end or (0 if status == "running" else (updated or created)) or 0)
        when = int(finish or begin or updated or created or 0)
        entries.append({
            "id": call_id or f"{mid}:{when}",
            "name": name,
            "station": station,
            "label": label or name,
            "status": status,
            "start_ms": begin,
            "end_ms": finish,
            "time_ms": when,
            "elapsed_s": _elapsed(begin, finish, now_ms),
        })
    entries.sort(key=lambda e: e["time_ms"])
    return entries


def _pct(tokens: int, limit: int) -> float | None:
    if not limit or tokens <= 0:
        return None
    return max(0.0, min(100.0, tokens / limit * 100.0))


def _session_info(sid, title, directory, agent, model, source="opencode",
                  cost=0.0, updated=0):
    return {
        "id": sid,
        "title": title or "Sessione",
        "directory": directory or "",
        "project": os.path.basename(str(directory or "").rstrip("\\/")) or "",
        "agent": agent or "",
        "model": model,
        "source": source,
        "cost": float(cost or 0.0),
        "updated_ms": int(updated or 0),
    }


def _assemble(session, events, tokens, limit, now_ms, children=0,
              children_active=False, model_active=False, proc_count=None,
              subagents=None):
    users = sum(1 for e in events if e.get("kind") == "user")
    models = sum(1 for e in events if e.get("kind") == "model")
    tools = [e for e in events if e.get("kind") == "tool"]
    plan_tools = {"todowrite", "update_plan", "plan"}

    counts = {sid: 0 for sid, _ in STATIONS}
    errors = {sid: 0 for sid, _ in STATIONS}
    active = {sid: False for sid, _ in STATIONS}
    running = []
    for entry in tools:
        station = entry.get("station", "shell")
        counts[station] = counts.get(station, 0) + 1
        if entry.get("status") == "error":
            errors[station] = errors.get(station, 0) + 1
        if entry.get("status") == "running":
            fresh = now_ms - int(entry.get("time_ms") or 0) < RUNNING_MS
            if fresh and (proc_count is None or proc_count > 0):
                active[station] = True
                running.append(entry)
                entry["elapsed_s"] = _elapsed(entry.get("start_ms"), 0, now_ms)

    counts["you"] = users + sum(
        1 for e in tools
        if e.get("station") == "you" and (e.get("name") or "").lower() in plan_tools)
    counts["model"] = models
    active["model"] = bool(model_active)
    counts["agents"] = max(
        sum(1 for e in tools if e.get("station") == "agents"), int(children))
    active["agents"] = active.get("agents", False) or bool(children_active)

    stations = [
        {
            "id": sid,
            "label": label,
            "count": int(counts.get(sid) or 0),
            "errors": int(errors.get(sid) or 0),
            "active": bool(active.get(sid)),
        }
        for sid, label in STATIONS
    ]

    route_events = sorted(
        ((int(e.get("time_ms") or 0), e.get("station"))
         for e in events if e.get("kind") in ("user", "tool")),
        key=lambda pair: pair[0],
    )
    route = []
    for _ts, station in route_events:
        if station and (not route or route[-1] != station):
            route.append(station)
    route = route[-6:]

    feed = sorted(tools, key=lambda e: int(e.get("time_ms") or 0), reverse=True)[:6]
    now = None
    if running:
        item = max(running, key=lambda e: int(e.get("time_ms") or 0))
        now = {
            "station": item.get("station"),
            "label": item.get("label"),
            "elapsed_s": item.get("elapsed_s"),
        }

    if subagents is None:
        subagents = [
            {
                "id": entry.get("id"),
                "title": entry.get("label"),
                "agent": entry.get("name"),
                "activity": entry.get("label"),
                "status": entry.get("status"),
                "elapsed_s": entry.get("elapsed_s"),
                "updated_ms": entry.get("time_ms"),
                "is_active": entry.get("status") == "running",
                "selectable": False,
            }
            for entry in tools if entry.get("station") == "agents"
        ]

    return {
        "session": session,
        "stations": stations,
        "route": route,
        "feed": feed,
        "entries": [
            {"id": e.get("id"), "station": e.get("station"),
             "status": e.get("status"), "time_ms": e.get("time_ms")}
            for e in tools[-40:]
        ],
        "subagents": subagents[:12],
        "now": now,
        "context": {
            "tokens": int(tokens or 0),
            "limit": int(limit or 0),
            "percent": _pct(int(tokens or 0), int(limit or 0)),
        },
        "errors": int(sum(errors.values())),
        "steps": models,
        "children": int(children),
    }


def build_map(con, sid, now_ms):
    row = _session_row(con, sid)
    if row is None:
        return None
    (_sid, title, directory, agent, model_json, updated, cost) = row

    messages = _message_rows(con, sid)
    entries = _entries(con, sid, now_ms)
    children = _child_rows(con, sid)
    proc_count = _opencode_process_count()

    last_model = None
    last_tokens = None
    model_active = False
    newest_assistant = True
    for (mid, typ, seq, created, mupdated, model_id, provider, completed,
         t_in, t_out, t_reason, t_cache_r, t_cache_w, mcost, outcome) in messages:
        if typ != "assistant":
            continue
        if last_model is None:
            last_model = (model_id, provider)
        if last_tokens is None and (t_in is not None or t_cache_r is not None):
            last_tokens = {
                "total": int(t_in or 0) + int(t_out or 0) + int(t_reason or 0)
                + int(t_cache_r or 0) + int(t_cache_w or 0),
            }
        if newest_assistant:
            newest_assistant = False
            if completed is None and not outcome:
                if now_ms - int(mupdated or created or 0) < 5 * 60 * 1000:
                    model_active = True

    model = _model_info(model_json, *(last_model or (None, None)))
    tokens = (last_tokens or {}).get("total") or 0
    child_active = any(now_ms - int(c[3] or 0) < 90_000 for c in children)

    events = []
    for (mid, typ, seq, created, mupdated, *_rest) in messages:
        if typ == "user":
            events.append({"kind": "user", "time_ms": int(created or 0)})
        elif typ == "assistant":
            events.append({"kind": "model", "time_ms": int(created or 0)})
    for entry in entries:
        entry["kind"] = "tool"
        events.append(entry)

    session = _session_info(
        f"opencode:{_sid}", title, directory, agent, model,
        source="opencode", cost=cost, updated=updated)
    subagents = _child_subagents(con, _sid, now_ms)
    return _assemble(
        session, events, tokens, model.get("limit") or 0, now_ms,
        children=len(children), children_active=child_active,
        model_active=model_active, proc_count=proc_count,
        subagents=subagents or None,
    )


def _pretty_name(mid: str | None) -> str:
    low = (mid or "").lower()
    match = re.match(r"claude-(opus|sonnet|haiku)-(\d+)-(\d+)", low)
    if match:
        return f"Claude {match.group(1).title()} {match.group(2)}.{match.group(3)}"
    match = re.match(r"claude-(\d+)[.-](\d+)-(sonnet|opus|haiku)", low)
    if match:
        return f"Claude {match.group(3).title()} {match.group(1)}.{match.group(2)}"
    if low.startswith("gpt-"):
        return "GPT-" + low[4:].replace("-", " ").title()
    if re.match(r"^o\d", low):
        return low.upper()
    return _prettify(mid)


def _model_for(mid: str | None, provider: str = "", default_limit: int = 0):
    info = _model_info(None, provider, mid)
    pretty = _pretty_name(mid)
    if info.get("name") == _prettify(mid):
        info["name"] = pretty
    if not info.get("limit"):
        info["limit"] = int(default_limit)
    return info


def _read_jsonl(path: Path, max_lines: int = 30000) -> list[dict]:
    out: list[dict] = []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for index, line in enumerate(fh):
                if index >= max_lines:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    out.append(record)
    except OSError:
        pass
    return out


def _head_records(path: Path, max_lines: int = 300, max_bytes: int = 262144) -> list[dict]:
    out: list[dict] = []
    total = 0
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                total += len(line)
                if len(out) >= max_lines or total > max_bytes:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    out.append(record)
    except OSError:
        pass
    return out


def _map_cached(sid: str, path: Path, builder, now_ms: int):
    try:
        stat = path.stat()
    except OSError:
        return None
    signature = (stat.st_mtime_ns, stat.st_size)
    cached = _MAP_CACHE.get(sid)
    if cached and cached[0] == signature:
        board = cached[1]
        if not any(item.get("status") == "running" for item in board.get("feed") or []):
            return board
    board = builder(path, now_ms)
    if board is not None:
        _MAP_CACHE[sid] = (signature, board)
        if len(_MAP_CACHE) > 60:
            _MAP_CACHE.clear()
    return board


# --------------------------------------------------------------------------- #
# Claude Code
# --------------------------------------------------------------------------- #
def _claude_meta(path: Path, now_ms: int):
    key = str(path)
    try:
        stat = path.stat()
    except OSError:
        return None
    signature = (stat.st_mtime_ns, stat.st_size)
    cached = _CLAUDE_META.get(key)
    if cached and cached[0] == signature:
        return cached[1]

    cwd = ""
    title = ""
    model = ""
    sidechain_only = True
    for record in _head_records(path):
        cwd = record.get("cwd") or cwd
        kind = record.get("type")
        sidechain = bool(record.get("isSidechain"))
        if kind == "assistant":
            message = record.get("message") or {}
            if isinstance(message, dict):
                model = message.get("model") or model
            if not sidechain:
                sidechain_only = False
        elif kind == "user":
            message = record.get("message") or {}
            content = message.get("content") if isinstance(message, dict) else None
            has_result = isinstance(content, list) and any(
                isinstance(block, dict) and block.get("type") == "tool_result"
                for block in content)
            text = _content_text(content)
            if not sidechain:
                sidechain_only = False
                if text and not has_result and not title:
                    title = _clip(text, 80)
    if sidechain_only:
        return None

    project = os.path.basename(str(cwd).rstrip("\\/")) or path.parent.name
    info = {
        "id": f"claude:{path}",
        "source": "claude",
        "title": title or project or "Claude Code",
        "project": project,
        "directory": cwd,
        "agent": "claude",
        "model": _model_for(model, "anthropic", 200000)["name"],
        "model_id": model,
        "active": now_ms - int(stat.st_mtime * 1000) < 120_000,
        "updated_ms": int(stat.st_mtime * 1000),
        "relative": _relative(int(stat.st_mtime * 1000), now_ms),
    }
    _CLAUDE_META[key] = (signature, info)
    if len(_CLAUDE_META) > 80:
        _CLAUDE_META.clear()
    return info


def _claude_sessions(now_ms: int) -> list[dict]:
    root = CLAUDE_HOME / "projects"
    if not root.is_dir():
        return []
    try:
        files = sorted(root.rglob("*.jsonl"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []
    out = []
    for path in files[:SESSIONS * 2]:
        info = _claude_meta(path, now_ms)
        if info:
            out.append(info)
        if len(out) >= SESSIONS:
            break
    return out


def _claude_map(path: Path, now_ms: int):
    meta = _claude_meta(path, now_ms)
    if meta is None:
        return None
    entries: dict[str, dict] = {}
    events: list[dict] = []
    cwd = meta.get("directory") or ""
    model_id = meta.get("model_id") or ""
    title = ""
    tokens = 0
    latest_ts = 0
    latest_type = ""
    for record in _read_jsonl(path):
        ts = _iso_ms(record.get("timestamp"))
        cwd = record.get("cwd") or cwd
        if ts > latest_ts:
            latest_ts = ts
            latest_type = record.get("type") or ""
        kind = record.get("type")
        if kind == "assistant":
            message = record.get("message") or {}
            if not isinstance(message, dict):
                continue
            model_id = message.get("model") or model_id
            usage = message.get("usage") or {}
            if isinstance(usage, dict):
                total = (int(usage.get("input_tokens") or 0)
                         + int(usage.get("cache_read_input_tokens") or 0)
                         + int(usage.get("cache_creation_input_tokens") or 0)
                         + int(usage.get("output_tokens") or 0))
                if total:
                    tokens = total
            events.append({"kind": "model", "time_ms": ts})
            content = message.get("content") or []
            if not isinstance(content, list):
                continue
            for index, block in enumerate(content):
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                name = block.get("name") or "tool"
                tool_input = block.get("input") if isinstance(block.get("input"), dict) else {}
                station, label = classify(name, tool_input)
                entry_id = block.get("id") or f"claude:{ts}:{index}"
                entry = {
                    "kind": "tool", "id": entry_id, "name": name,
                    "station": station, "label": label or name,
                    "status": "running", "start_ms": ts, "end_ms": 0,
                    "time_ms": ts, "elapsed_s": _elapsed(ts, 0, now_ms),
                }
                entries[entry_id] = entry
                events.append(entry)
        elif kind == "user":
            message = record.get("message") or {}
            content = message.get("content") if isinstance(message, dict) else None
            has_result = False
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict) or block.get("type") != "tool_result":
                        continue
                    has_result = True
                    entry = entries.get(block.get("tool_use_id"))
                    if entry is not None:
                        entry["end_ms"] = ts
                        entry["time_ms"] = ts
                        entry["status"] = "error" if block.get("is_error") else "done"
                        entry["elapsed_s"] = _elapsed(entry["start_ms"], ts, now_ms)
            if not has_result and not record.get("isSidechain"):
                text = _content_text(content)
                if text:
                    events.append({"kind": "user", "time_ms": ts})
                    if not title:
                        title = _clip(text, 80)

    for entry in entries.values():
        if entry["status"] == "running":
            entry["elapsed_s"] = _elapsed(entry["start_ms"], 0, now_ms)
    model_active = (latest_type == "assistant"
                    and now_ms - latest_ts < 90_000
                    and not any(e["status"] == "running" for e in entries.values()))
    model = _model_for(model_id, "anthropic", 200000)
    session = _session_info(f"claude:{path}", title or meta.get("title"),
                            cwd, "claude", model, source="claude",
                            updated=meta.get("updated_ms") or 0)
    return _assemble(session, events, tokens, model.get("limit") or 0, now_ms,
                     model_active=model_active)


# --------------------------------------------------------------------------- #
# Codex CLI
# --------------------------------------------------------------------------- #
def _codex_meta(path: Path, now_ms: int):
    key = str(path)
    try:
        stat = path.stat()
    except OSError:
        return None
    signature = (stat.st_mtime_ns, stat.st_size)
    cached = _CODEX_META.get(key)
    if cached and cached[0] == signature:
        return cached[1]

    cwd = ""
    model = ""
    title = ""
    for record in _head_records(path):
        kind = record.get("type")
        payload = record.get("payload") or {}
        if not isinstance(payload, dict):
            payload = {}
        if kind in ("session_meta", "turn_context"):
            cwd = payload.get("cwd") or cwd
            model = payload.get("model") or model
        elif kind == "event_msg" and payload.get("type") == "user_message":
            text = payload.get("message") or payload.get("text")
            if isinstance(text, str) and text.strip() and not title:
                title = _clip(text, 80)
        elif (kind == "response_item" and payload.get("type") == "message"
              and payload.get("role") == "user"):
            text = _content_text(payload.get("content"))
            if text and not title:
                title = _clip(text, 80)

    project = os.path.basename(str(cwd).rstrip("\\/")) or path.parent.name
    info = {
        "id": f"codex:{path}",
        "source": "codex",
        "title": title or project or "Codex",
        "project": project,
        "directory": cwd,
        "agent": "codex",
        "model": _model_for(model, "openai", 200000)["name"],
        "model_id": model,
        "active": now_ms - int(stat.st_mtime * 1000) < 120_000,
        "updated_ms": int(stat.st_mtime * 1000),
        "relative": _relative(int(stat.st_mtime * 1000), now_ms),
    }
    _CODEX_META[key] = (signature, info)
    if len(_CODEX_META) > 80:
        _CODEX_META.clear()
    return info


def _codex_sessions(now_ms: int) -> list[dict]:
    root = CODEX_HOME / "sessions"
    if not root.is_dir():
        return []
    try:
        files = sorted(root.rglob("*.jsonl"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []
    out = []
    for path in files[:SESSIONS * 2]:
        info = _codex_meta(path, now_ms)
        if info:
            out.append(info)
        if len(out) >= SESSIONS:
            break
    return out


def _codex_args(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return {"command": value}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _codex_map(path: Path, now_ms: int):
    meta = _codex_meta(path, now_ms)
    if meta is None:
        return None
    entries: dict[str, dict] = {}
    events: list[dict] = []
    cwd = meta.get("directory") or ""
    model_id = meta.get("model_id") or ""
    title = ""
    tokens = 0
    limit = 0
    latest_ts = 0
    latest_kind = ""
    user_events = 0
    for record in _read_jsonl(path):
        ts = _iso_ms(record.get("timestamp"))
        kind = record.get("type")
        payload = record.get("payload") or {}
        if not isinstance(payload, dict):
            payload = {}
        if ts > latest_ts:
            latest_ts = ts
        if kind in ("session_meta", "turn_context"):
            cwd = payload.get("cwd") or cwd
            model_id = payload.get("model") or model_id
        elif kind == "event_msg":
            ptype = payload.get("type")
            if ptype == "user_message":
                text = payload.get("message") or payload.get("text")
                if isinstance(text, str) and text.strip():
                    events.append({"kind": "user", "time_ms": ts})
                    user_events += 1
                    if not title:
                        title = _clip(text, 80)
            elif ptype == "token_count":
                info = payload.get("info") or {}
                usage = info.get("last_token_usage") or info.get("total_token_usage") or {}
                if isinstance(usage, dict):
                    total = usage.get("total_tokens")
                    if total is None:
                        total = (int(usage.get("input_tokens") or 0)
                                 + int(usage.get("cached_input_tokens") or 0)
                                 + int(usage.get("output_tokens") or 0)
                                 + int(usage.get("reasoning_output_tokens") or 0))
                    if total:
                        tokens = int(total)
                window = info.get("model_context_window")
                if window:
                    limit = int(window)
        elif kind == "response_item":
            ptype = payload.get("type")
            if ptype == "message":
                if payload.get("role") == "assistant":
                    events.append({"kind": "model", "time_ms": ts})
                    if ts >= latest_ts:
                        latest_kind = "assistant"
                elif payload.get("role") == "user" and user_events == 0:
                    text = _content_text(payload.get("content"))
                    if text:
                        events.append({"kind": "user", "time_ms": ts})
                        if not title:
                            title = _clip(text, 80)
            elif ptype in ("function_call", "custom_tool_call"):
                if ts >= latest_ts:
                    latest_kind = "tool"
                name = payload.get("name") or "tool"
                call_id = payload.get("call_id") or payload.get("id") or f"codex:{ts}"
                tool_input = _codex_args(payload.get("arguments") or payload.get("input"))
                station, label = classify(name, tool_input)
                entry = {
                    "kind": "tool", "id": call_id, "name": name,
                    "station": station, "label": label or name,
                    "status": "running", "start_ms": ts, "end_ms": 0,
                    "time_ms": ts, "elapsed_s": _elapsed(ts, 0, now_ms),
                }
                entries[call_id] = entry
                events.append(entry)
            elif ptype in ("function_call_output", "custom_tool_call_output"):
                if ts >= latest_ts:
                    latest_kind = "output"
                call_id = payload.get("call_id") or payload.get("id")
                entry = entries.get(call_id)
                if entry is not None:
                    output = payload.get("output")
                    failed = False
                    if isinstance(output, dict):
                        failed = output.get("success") is False or bool(output.get("error"))
                    elif isinstance(output, str):
                        failed = ('"success": false' in output.lower()
                                  or '"success":false' in output.lower())
                    entry["end_ms"] = ts
                    entry["time_ms"] = ts
                    entry["status"] = "error" if failed else "done"
                    entry["elapsed_s"] = _elapsed(entry["start_ms"], ts, now_ms)

    for entry in entries.values():
        if entry["status"] == "running":
            entry["elapsed_s"] = _elapsed(entry["start_ms"], 0, now_ms)
    model_active = (latest_kind == "assistant"
                    and now_ms - latest_ts < 90_000
                    and not any(e["status"] == "running" for e in entries.values()))
    model = _model_for(model_id, "openai", 200000)
    if not limit:
        limit = model.get("limit") or 200000
    session = _session_info(f"codex:{path}", title or meta.get("title"),
                            cwd, "codex", model, source="codex",
                            updated=meta.get("updated_ms") or 0)
    return _assemble(session, events, tokens, limit, now_ms,
                     model_active=model_active)


# --------------------------------------------------------------------------- #
# Cursor
# --------------------------------------------------------------------------- #
CURSOR_DB = CURSOR_HOME / "User" / "globalStorage" / "state.vscdb"


def _cursor_connect():
    if not CURSOR_DB.exists():
        return None
    try:
        uri = CURSOR_DB.as_uri() + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=2.0)
        con.execute("PRAGMA query_only=1")
        return con
    except sqlite3.Error:
        return None


def _cursor_value(con, key: str):
    try:
        row = con.execute("SELECT value FROM cursorDiskKV WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    if not row:
        return None
    try:
        value = json.loads(row[0])
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _cursor_composer(con, composer_id: str):
    return _cursor_value(con, f"composerData:{composer_id}")


def _cursor_bubble(con, composer_id: str, bubble_id: str, composer: dict):
    conversation = composer.get("conversationMap") or {}
    if isinstance(conversation, dict):
        value = conversation.get(bubble_id)
        if isinstance(value, dict) and ("text" in value or "toolFormerData" in value
                                        or "toolCalls" in value):
            return value
    return _cursor_value(con, f"bubbleId:{composer_id}:{bubble_id}")


def _cursor_bubble_ids(composer: dict) -> list[str]:
    out = []
    headers = composer.get("fullConversationHeadersOnly") or []
    if isinstance(headers, list):
        for item in headers:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                bubble_id = item.get("bubbleId") or item.get("id")
                if isinstance(bubble_id, str):
                    out.append(bubble_id)
    conversation = composer.get("conversationMap") or {}
    if isinstance(conversation, dict):
        for bubble_id in conversation:
            if bubble_id not in out:
                out.append(bubble_id)
    return out


def _cursor_title(con, composer_id: str, composer: dict) -> str:
    for bubble_id in _cursor_bubble_ids(composer)[:8]:
        bubble = _cursor_bubble(con, composer_id, bubble_id, composer)
        if bubble and bubble.get("type") in (1, "user"):
            text = _clip(bubble.get("text") or "", 80)
            if text:
                return text
    return _clip(composer.get("text") or "", 80)


def _cursor_model(composer: dict, bubbles) -> str:
    config = composer.get("modelConfig") or {}
    if isinstance(config, dict):
        for key in ("modelName", "model", "name"):
            value = config.get(key)
            if isinstance(value, str) and value and value.lower() != "default":
                return value
    for bubble in reversed(bubbles):
        value = bubble.get("modelName") or bubble.get("model")
        if isinstance(value, str) and value and value.lower() != "default":
            return value
    return "Cursor"


def _cursor_sessions(now_ms: int) -> list[dict]:
    con = _cursor_connect()
    if con is None:
        return []
    try:
        rows = con.execute(
            """
            SELECT composerId, workspaceId, createdAt, lastUpdatedAt, isArchived,
                   isSubagent, recency, value
            FROM composerHeaders
            WHERE isArchived = 0 AND isSubagent = 0
            ORDER BY COALESCE(lastUpdatedAt, recency, createdAt) DESC
            LIMIT ?
            """,
            (SESSIONS * 2,),
        ).fetchall()
        items = []
        drafts = []
        for (cid, workspace, created, updated, _arch, _sub, recency, value) in rows:
            try:
                header = json.loads(value) if value else {}
            except (TypeError, ValueError):
                header = {}
            if not isinstance(header, dict):
                header = {}
            stamp = int(updated or recency or created or 0)
            composer = _cursor_composer(con, cid) or {}
            bubbles = []
            for bubble_id in _cursor_bubble_ids(composer)[:12]:
                bubble = _cursor_bubble(con, cid, bubble_id, composer)
                if bubble:
                    bubbles.append(bubble)
            title = _cursor_title(con, cid, composer) or workspace or "Chat Cursor"
            if not bubbles and not _clip(composer.get("text") or "", 80):
                continue
            if header.get("isEphemeral") and not bubbles:
                continue
            item = {
                "id": f"cursor:{cid}",
                "source": "cursor",
                "title": title,
                "project": workspace or "Cursor",
                "directory": workspace or "",
                "agent": "cursor",
                "model": _model_for(_cursor_model(composer, bubbles), "cursor", 200000)["name"],
                "model_id": _cursor_model(composer, bubbles),
                "active": now_ms - stamp < 120_000,
                "updated_ms": stamp,
                "relative": _relative(stamp, now_ms),
            }
            (drafts if header.get("isDraft") else items).append(item)
        return (items or drafts)[:SESSIONS]
    except sqlite3.Error:
        return []
    finally:
        con.close()


def _cursor_tools(bubble: dict) -> list[tuple[str, dict, str]]:
    out = []
    tool = bubble.get("toolFormerData")
    if isinstance(tool, str):
        try:
            tool = json.loads(tool)
        except ValueError:
            tool = None
    if isinstance(tool, dict):
        name = tool.get("name") or tool.get("tool") or "tool"
        params = _codex_args(tool.get("params") or tool.get("arguments"))
        status = str(tool.get("status") or "").lower()
        out.append((str(name), params, status))
    calls = bubble.get("toolCalls")
    if isinstance(calls, list):
        for call in calls:
            if not isinstance(call, dict):
                continue
            function = call.get("function") if isinstance(call.get("function"), dict) else {}
            name = call.get("name") or function.get("name") or "tool"
            params = _codex_args(call.get("arguments") or function.get("arguments")
                                 or call.get("input"))
            out.append((str(name), params, "done"))
    return out


def _cursor_map(composer_id: str, now_ms: int):
    con = _cursor_connect()
    if con is None:
        return None
    try:
        row = con.execute(
            """
            SELECT composerId, workspaceId, createdAt, lastUpdatedAt, value
            FROM composerHeaders WHERE composerId = ?
            """,
            (composer_id,),
        ).fetchone()
        if row is None:
            return None
        _cid, workspace, created, updated, value = row
        try:
            header = json.loads(value) if value else {}
        except (TypeError, ValueError):
            header = {}
        composer = _cursor_composer(con, composer_id) or {}
        bubble_ids = _cursor_bubble_ids(composer)
        bubbles = []
        for bubble_id in bubble_ids:
            bubble = _cursor_bubble(con, composer_id, bubble_id, composer)
            if bubble:
                bubbles.append(bubble)
        bubbles.sort(key=lambda b: int(b.get("createdAt") or 0))
        events = []
        title = ""
        tokens = 0
        latest_ts = 0
        latest_assistant = False
        running = 0
        for index, bubble in enumerate(bubbles):
            ts = int(bubble.get("createdAt") or 0)
            latest_ts = max(latest_ts, ts)
            btype = bubble.get("type")
            text = bubble.get("text")
            if btype in (1, "user"):
                latest_assistant = False
                if isinstance(text, str) and text.strip():
                    events.append({"kind": "user", "time_ms": ts})
                    if not title:
                        title = _clip(text, 80)
            elif btype in (2, "assistant"):
                latest_assistant = True
                events.append({"kind": "model", "time_ms": ts})
                count = bubble.get("tokenCount")
                if isinstance(count, (int, float)) and count > 0:
                    tokens = int(count)
                for tool_index, (name, params, status) in enumerate(_cursor_tools(bubble)):
                    station, label = classify(name, params)
                    if status in ("error", "failed"):
                        state = "error"
                    elif status in ("running", "pending", "generating"):
                        state = "running"
                    else:
                        state = "done"
                    if state == "running":
                        running += 1
                    entry = {
                        "kind": "tool",
                        "id": f"cursor:{composer_id}:{index}:{tool_index}",
                        "name": name, "station": station, "label": label or name,
                        "status": state, "start_ms": ts,
                        "end_ms": ts if state != "running" else 0,
                        "time_ms": ts,
                        "elapsed_s": _elapsed(ts, ts if state != "running" else 0, now_ms),
                    }
                    events.append(entry)
        if not title:
            title = _cursor_title(con, composer_id, composer) or workspace or "Chat Cursor"
        model_name = _cursor_model(composer, bubbles)
        model = _model_for(model_name, "cursor", 200000)
        stamp = int(updated or created or latest_ts or 0)
        percent = composer.get("contextUsagePercent")
        if not tokens and isinstance(percent, (int, float)) and percent > 0:
            value = float(percent) * 100.0 if float(percent) <= 1.0 else float(percent)
            tokens = int(value / 100.0 * (model.get("limit") or 200000))
        session = _session_info(f"cursor:{composer_id}", title,
                                workspace or "", "cursor", model,
                                source="cursor", updated=stamp)
        model_active = bool(latest_assistant and now_ms - latest_ts < 90_000
                            and running == 0)
        return _assemble(session, events, tokens, model.get("limit") or 200000,
                         now_ms, model_active=model_active)
    except sqlite3.Error:
        return None
    finally:
        con.close()
def _child_activity(con, child_id, now_ms):
    row = con.execute(
        """
        SELECT m.time_created, m.time_updated,
               json_extract(j.value,'$.name'),
               json_extract(j.value,'$.state.status'),
               substr(json_extract(j.value,'$.state.input.command'),1,200),
               json_extract(j.value,'$.state.input.filePath'),
               json_extract(j.value,'$.state.input.path'),
               json_extract(j.value,'$.state.input.url'),
               json_extract(j.value,'$.state.input.description'),
               json_extract(j.value,'$.state.input.subagent_type'),
               json_extract(j.value,'$.state.input.name'),
               json_extract(j.value,'$.state.title'),
               json_extract(j.value,'$.state.error')
        FROM session_message m, json_each(m.data,'$.content') j
        WHERE m.session_id = ? AND m.type = 'assistant'
          AND json_extract(j.value,'$.type') = 'tool'
        ORDER BY m.seq DESC, m.time_created DESC
        LIMIT 1
        """,
        (child_id,),
    ).fetchone()
    if row:
        (created, updated, name, raw_status, command, file_path, path, url,
         description, subagent_type, input_name, title, error) = row
        tool_input = {
            "command": command or "", "filePath": file_path or path or "",
            "url": url or "", "description": description or "",
            "subagent_type": subagent_type or "", "name": input_name or "",
        }
        _station, label = classify(name or "tool", tool_input, title or "")
        state = _status(raw_status, created, updated if raw_status != "running" else 0, error)
        active = state == "running" and now_ms - int(created or 0) < RUNNING_MS
        return label or name or "tool", state, _elapsed(created, 0 if active else updated, now_ms), active

    row = con.execute(
        """
        SELECT type, time_created, time_updated,
               json_extract(data,'$.time.completed')
        FROM session_message WHERE session_id = ?
        ORDER BY seq DESC, time_created DESC LIMIT 1
        """,
        (child_id,),
    ).fetchone()
    if row:
        kind, created, updated, completed = row
        if kind == "assistant" and completed is None and now_ms - int(created or 0) < 5 * 60 * 1000:
            return "sta pensando", "running", _elapsed(created, 0, now_ms), True
        if kind == "user":
            return "in attesa", "idle", None, False
    return "in attesa", "idle", None, False


def _child_subagents(con, parent_id, now_ms):
    out = []
    for (child_id, title, agent, updated) in _child_rows(con, parent_id)[:12]:
        activity, state, elapsed, active = _child_activity(con, child_id, now_ms)
        if now_ms - int(updated or 0) < 90_000 and state != "error":
            state = "running"
        out.append({
            "id": f"opencode:{child_id}",
            "title": title or "Subagente",
            "agent": agent or "subagent",
            "activity": activity,
            "status": state,
            "elapsed_s": elapsed,
            "updated_ms": int(updated or 0),
            "is_active": bool(active or state == "running"),
            "selectable": False,
        })
    return out


def _opencode_sessions(con, now_ms):
    items = []
    for (sid, title, directory, agent, model_json, updated, cost) in _session_rows(con):
        model = _model_info(model_json)
        items.append({
            "id": f"opencode:{sid}",
            "source": "opencode",
            "title": title or "Sessione",
            "project": os.path.basename(str(directory or "").rstrip("\\/")) or "",
            "directory": directory or "",
            "agent": agent or "",
            "model": model["name"],
            "active": now_ms - int(updated or 0) < 120_000,
            "updated_ms": int(updated or 0),
            "relative": _relative(int(updated or 0), now_ms),
        })
    return items


def _load_session_info(sid: str, con, now_ms: int):
    source, _, raw = sid.partition(":")
    if source == "opencode" and con is not None:
        row = _session_row(con, raw)
        if row:
            (_sid, title, directory, agent, model_json, updated, _cost) = row
            model = _model_info(model_json)
            return {
                "id": sid, "source": "opencode", "title": title or "Sessione",
                "project": os.path.basename(str(directory or "").rstrip("\\/")) or "",
                "directory": directory or "", "agent": agent or "",
                "model": model["name"],
                "active": now_ms - int(updated or 0) < 120_000,
                "updated_ms": int(updated or 0),
                "relative": _relative(int(updated or 0), now_ms),
            }
    if source == "claude" and raw:
        return _claude_meta(Path(raw), now_ms)
    if source == "codex" and raw:
        return _codex_meta(Path(raw), now_ms)
    if source == "cursor" and raw:
        for item in _cursor_sessions(now_ms):
            if item.get("id") == sid:
                return item
    return None


def _build_session_map(sid: str, con, now_ms: int):
    source, _, raw = sid.partition(":")
    try:
        if source == "opencode" and con is not None:
            return build_map(con, raw, now_ms)
        if source == "claude" and raw:
            return _map_cached(sid, Path(raw), _claude_map, now_ms)
        if source == "codex" and raw:
            return _map_cached(sid, Path(raw), _codex_map, now_ms)
        if source == "cursor" and raw:
            return _cursor_map(raw, now_ms)
    except Exception:
        return None
    return None


def snapshot(selected: str = ""):
    now_ms = int(time.time() * 1000)
    con = None
    sessions = []
    try:
        if os.path.exists(DB_PATH):
            try:
                con = _connect_readonly()
                sessions.extend(_opencode_sessions(con, now_ms))
            except sqlite3.Error:
                con = None
        for loader in (_claude_sessions, _codex_sessions, _cursor_sessions):
            try:
                sessions.extend(loader(now_ms))
            except Exception:
                continue

        seen = set()
        unique = []
        for item in sessions:
            sid = item.get("id")
            if sid and sid not in seen:
                seen.add(sid)
                unique.append(item)
        sessions = unique
        sessions.sort(key=lambda s: int(s.get("updated_ms") or 0), reverse=True)

        chosen = selected or ""
        if chosen and ":" not in chosen and chosen.startswith("ses_"):
            chosen = "opencode:" + chosen
        if chosen and not any(s.get("id") == chosen for s in sessions):
            info = _load_session_info(chosen, con, now_ms)
            if info:
                sessions.insert(0, info)
            else:
                chosen = ""
        active_id = chosen or (sessions[0]["id"] if sessions else "")
        board = _build_session_map(active_id, con, now_ms) if active_id else None
        return {
            "selected": chosen,
            "sessions": sessions,
            "map": board,
            "now_ms": now_ms,
        }
    finally:
        if con is not None:
            con.close()


class WorkMapProvider(QObject):
    updated = Signal(object)

    def __init__(self, cfg: dict, selected: str = ""):
        super().__init__()
        self._cfg = cfg
        self._selected = selected or ""
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._log = lambda *a: None

    def set_logger(self, fn) -> None:
        self._log = fn

    def select(self, sid: str) -> None:
        self._selected = sid or ""
        self._wake.set()

    def start(self) -> None:
        if not (os.path.exists(DB_PATH) or CLAUDE_HOME.exists()
                or CODEX_HOME.exists() or CURSOR_DB.exists()):
            self._log("work map: no OpenCode, Claude Code, Codex or Cursor data found")
            return
        self._thread = threading.Thread(target=self._run, name="workmap", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(2.0)

    def _run(self) -> None:
        interval = max(0.7, float(self._cfg.get("workmap_poll_ms", 1500)) / 1000.0)
        while not self._stop.is_set():
            try:
                self.updated.emit(snapshot(self._selected))
            except sqlite3.OperationalError as exc:
                self._log(f"work map db busy: {exc}")
            except Exception as exc:
                self._log(f"work map error: {exc}")
            self._wake.wait(interval)
            self._wake.clear()
