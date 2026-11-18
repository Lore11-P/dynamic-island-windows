from __future__ import annotations

import datetime as _dt
import json
import os
import threading
import time
import urllib.parse
from pathlib import Path

from PySide6.QtCore import QObject, Signal

HOME = Path(os.path.expanduser("~"))
CODEX_HOME = Path(os.environ.get("CODEX_HOME") or (HOME / ".codex"))
CLAUDE_HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (HOME / ".claude"))
_APPDATA = Path(
    os.environ.get("APPDATA")
    or os.environ.get("XDG_CONFIG_HOME")
    or (HOME / ".config")
)
CURSOR_HOME = Path(os.environ.get("CURSOR_DATA_DIR") or (_APPDATA / "Cursor"))

ACTIVE_MS = 90_000
PENDING_MS = 15 * 60_000
STALE_FILE_MS = 10 * 60_000
TAIL_BYTES = 160 * 1024


def _iso_ms(value) -> int:
    if not isinstance(value, str) or not value:
        return 0
    try:
        return int(_dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return 0


def _clip(text, limit=64) -> str:
    if not isinstance(text, str):
        return ""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "\u2026"


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return " ".join(parts)
    return ""


def _tail_records(path: Path, max_lines: int = 120) -> list[dict]:
    try:
        size = path.stat().st_size
        with open(path, "rb") as fh:
            fh.seek(max(0, size - TAIL_BYTES))
            raw = fh.read()
    except OSError:
        return []
    lines = raw.decode("utf-8", "ignore").splitlines()
    if size > TAIL_BYTES and lines:
        lines = lines[1:]
    out: list[dict] = []
    for line in lines[-max_lines:]:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _summary(tool: str, data) -> str:
    if not isinstance(data, dict):
        return ""
    if tool in ("shell", "local_shell", "bash", "Bash"):
        cmd = data.get("command")
        if isinstance(cmd, list):
            cmd = " ".join(str(c) for c in cmd)
        if isinstance(cmd, str) and cmd.strip():
            return _clip(cmd.splitlines()[0])
    for key in ("file_path", "filePath", "path", "pattern", "query", "url",
                "description", "prompt", "input"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return _clip(val.splitlines()[0])
    for val in data.values():
        if isinstance(val, str) and val.strip():
            return _clip(val.splitlines()[0])
    return ""


_READ = {"read", "read_file", "notebookread", "view_image"}
_EDIT = {"edit", "write", "multiedit", "apply_patch", "write_file", "notebookedit"}
_SEARCH = {"grep", "grep_files", "glob", "search"}
_WEB = {"webfetch", "websearch", "web_search"}


def _activity(tool: str, data) -> str:
    name = tool or "tool"
    low = name.lower()
    summary = _summary(name, data)
    if low in ("shell", "local_shell", "bash"):
        return f"running bash: {summary}" if summary else "running bash"
    if low in _READ:
        return f"reading {summary}".strip()
    if low in _EDIT:
        return f"editing {summary}".strip()
    if low in _SEARCH:
        return f"searching {summary}".strip()
    if low in _WEB:
        return f"searching web: {summary}" if summary else "searching web"
    if low in ("task", "spawn_agent"):
        return f"delegating {summary}".strip()
    if low in ("todowrite", "update_plan", "todoread"):
        return "updating plan"
    return f"running {name}: {summary}" if summary else f"running {name}"


def _project_name(path: str | None) -> str:
    if not path:
        return ""
    return os.path.basename(str(path).rstrip("\\/")) or str(path)


# --------------------------------------------------------------------------- #
# Codex CLI
# --------------------------------------------------------------------------- #
def _codex_sessions() -> list[dict]:
    root = CODEX_HOME / "sessions"
    if not root.is_dir():
        return []
    try:
        files = sorted(root.rglob("*.jsonl"),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:3]
    except OSError:
        return []
    now = time.time()
    items: list[dict] = []
    for path in files:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if now - mtime > STALE_FILE_MS:
            continue
        records = _tail_records(path)
        if not records:
            continue

        cwd = ""
        model = ""
        title = ""
        activity = "thinking"
        tool = ""
        tool_input = ""
        last_kind = ""
        started_ms = 0

        for rec in records:
            typ = rec.get("type")
            payload = rec.get("payload") or {}
            if not isinstance(payload, dict):
                payload = {}
            if typ in ("session_meta", "turn_context"):
                cwd = payload.get("cwd") or cwd
                model = payload.get("model") or model
            elif typ == "event_msg":
                ptype = payload.get("type")
                if ptype == "agent_reasoning":
                    activity, last_kind = "thinking", "reasoning"
                elif ptype == "agent_message":
                    activity, last_kind = "writing response", "message"
                elif ptype == "task_complete":
                    last_kind = "complete"
                elif ptype == "turn_aborted":
                    last_kind = "aborted"
                elif ptype == "user_message":
                    text = payload.get("message") or payload.get("text")
                    if text:
                        title = _clip(text)
            elif typ == "response_item":
                ptype = payload.get("type")
                if ptype == "message":
                    role = payload.get("role")
                    text = _content_text(payload.get("content"))
                    if role == "user" and text:
                        title = _clip(text)
                    elif role == "assistant" and text:
                        activity, last_kind = "writing response", "message"
                elif ptype == "reasoning":
                    activity, last_kind = "thinking", "reasoning"
                elif ptype == "function_call":
                    tool = payload.get("name") or "tool"
                    args = payload.get("arguments")
                    data = {}
                    if isinstance(args, str):
                        try:
                            data = json.loads(args)
                        except ValueError:
                            data = {}
                    elif isinstance(args, dict):
                        data = args
                    tool_input = _summary(tool, data)
                    activity = _activity(tool, data)
                    last_kind = "call"
                    started_ms = _iso_ms(rec.get("timestamp"))
                elif ptype == "function_call_output":
                    last_kind = "output"
                    activity = "thinking"

        if last_kind in ("complete", "aborted"):
            continue
        pending = last_kind == "call" and started_ms and (now * 1000 - started_ms) < PENDING_MS
        recent = (now - mtime) * 1000 < ACTIVE_MS
        if not (pending or recent):
            continue

        project = _project_name(cwd)
        items.append({
            "id": f"codex:{path}",
            "source": "codex",
            "agent": "codex",
            "title": title or project or "Codex",
            "directory": cwd or "",
            "model": model or "Codex",
            "activity": activity,
            "is_active": True,
            "last_activity": int(mtime * 1000),
            "tool": tool or None,
            "tool_input": tool_input,
            "tool_elapsed_s": max(0.0, round((now * 1000 - started_ms) / 1000.0, 1))
            if pending else None,
            "current_todo": None,
            "todos_done": 0,
            "todos_total": 0,
            "is_subagent": False,
            "time_created": int(mtime * 1000),
        })
    return items


# --------------------------------------------------------------------------- #
# Claude Code
# --------------------------------------------------------------------------- #
def _claude_sessions() -> list[dict]:
    root = CLAUDE_HOME / "projects"
    if not root.is_dir():
        return []
    try:
        files = sorted(root.rglob("*.jsonl"),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:3]
    except OSError:
        return []
    now = time.time()
    items: list[dict] = []
    for path in files:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if now - mtime > STALE_FILE_MS:
            continue
        records = _tail_records(path)
        if not records:
            continue

        cwd = ""
        model = ""
        title = ""
        activity = "thinking"
        tool = ""
        tool_input = ""
        last_kind = ""
        started_ms = 0
        sidechain = False

        for rec in records:
            if not isinstance(rec, dict):
                continue
            cwd = rec.get("cwd") or cwd
            if rec.get("isSidechain"):
                sidechain = True
            typ = rec.get("type")
            if typ == "assistant":
                msg = rec.get("message") or {}
                if isinstance(msg, dict):
                    model = msg.get("model") or model
                    content = msg.get("content") or []
                    if isinstance(content, list):
                        for block in content:
                            if not isinstance(block, dict):
                                continue
                            btype = block.get("type")
                            if btype == "tool_use":
                                tool = block.get("name") or "tool"
                                data = block.get("input") or {}
                                tool_input = _summary(tool, data)
                                activity = _activity(tool, data)
                                last_kind = "tool"
                                started_ms = _iso_ms(rec.get("timestamp"))
                            elif btype == "text":
                                text = block.get("text")
                                if isinstance(text, str) and text.strip():
                                    activity = "writing response"
                                    last_kind = "text"
            elif typ == "user":
                msg = rec.get("message") or {}
                content = msg.get("content") if isinstance(msg, dict) else None
                if isinstance(content, str) and content.strip():
                    title = _clip(content)
                elif isinstance(content, list):
                    has_result = False
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "tool_result":
                            has_result = True
                        elif isinstance(block, dict) and block.get("type") == "text":
                            text = block.get("text")
                            if isinstance(text, str) and text.strip():
                                title = _clip(text)
                    if has_result:
                        last_kind = "result"
                        activity = "thinking"

        if last_kind == "tool" and started_ms and (now * 1000 - started_ms) < PENDING_MS:
            active = True
        else:
            active = (now - mtime) * 1000 < ACTIVE_MS
        if not active:
            continue

        project = _project_name(cwd)
        items.append({
            "id": f"claude:{path}",
            "source": "claude",
            "agent": "claude",
            "title": title or project or "Claude Code",
            "directory": cwd or "",
            "model": model or "Claude",
            "activity": activity,
            "is_active": True,
            "last_activity": int(mtime * 1000),
            "tool": tool or None,
            "tool_input": tool_input,
            "tool_elapsed_s": max(0.0, round((now * 1000 - started_ms) / 1000.0, 1))
            if last_kind == "tool" and started_ms else None,
            "current_todo": None,
            "todos_done": 0,
            "todos_total": 0,
            "is_subagent": sidechain,
            "time_created": int(mtime * 1000),
        })
    return items


# --------------------------------------------------------------------------- #
# Cursor
# --------------------------------------------------------------------------- #
def _process_names() -> set[str]:
    names: set[str] = set()
    from .. import platform
    if not platform.IS_WINDOWS:
        try:
            import psutil
            for proc in psutil.process_iter(["name"]):
                name = (proc.info.get("name") or "").lower()
                if name:
                    names.add(name)
        except Exception:
            pass
        return names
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
            return names
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            exe = (entry.szExeFile or "").lower()
            if exe:
                names.add(exe)
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        kernel32.CloseHandle(snap)
    except Exception:
        pass
    return names


def _cursor_sessions() -> list[dict]:
    if not os.environ.get("CURSOR_DATA_DIR") and not (
            {"cursor.exe", "cursor"} & _process_names()):
        return []
    storage = CURSOR_HOME / "User" / "workspaceStorage"
    if not storage.is_dir():
        return []
    now = time.time()
    best: tuple[float, Path] | None = None
    try:
        for folder in storage.iterdir():
            if not folder.is_dir():
                continue
            mtime = 0.0
            for name in ("state.vscdb", "workspace.json"):
                try:
                    mtime = max(mtime, (folder / name).stat().st_mtime)
                except OSError:
                    continue
            if mtime and (best is None or mtime > best[0]):
                best = (mtime, folder)
    except OSError:
        return []
    if best is None:
        return []
    mtime, folder = best
    if (now - mtime) * 1000 > ACTIVE_MS:
        return []

    path = ""
    try:
        data = json.loads((folder / "workspace.json").read_text(encoding="utf-8-sig"))
        uri = data.get("folder") or data.get("workspace") or ""
        if isinstance(uri, str) and uri.startswith("file:///"):
            path = urllib.parse.unquote(uri[8:])
        elif isinstance(uri, str):
            path = uri
    except Exception:
        pass

    name = _project_name(path) or folder.name[:8]
    return [{
        "id": f"cursor:{folder.name}",
        "source": "cursor",
        "agent": "cursor",
        "title": name or "Cursor",
        "directory": path,
        "model": "Cursor",
        "activity": "workspace active",
        "is_active": True,
        "last_activity": int(mtime * 1000),
        "tool": None,
        "tool_input": "",
        "tool_elapsed_s": None,
        "current_todo": None,
        "todos_done": 0,
        "todos_total": 0,
        "is_subagent": False,
        "time_created": int(mtime * 1000),
    }]


def snapshot() -> dict:
    items: list[dict] = []
    for fn in (_codex_sessions, _claude_sessions, _cursor_sessions):
        try:
            items.extend(fn())
        except Exception:
            continue
    items.sort(key=lambda s: s.get("last_activity") or 0, reverse=True)
    return {"sessions": items[:8]}


class ExternalAgentsProvider(QObject):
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
        self._thread = threading.Thread(target=self._run, name="external-agents", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)

    def _run(self) -> None:
        interval = max(1.5, float(self._cfg.get("external_poll_ms", 3000)) / 1000.0)
        while not self._stop.wait(interval):
            try:
                self.updated.emit(snapshot())
            except Exception as exc:
                self._log(f"external agents error: {exc}")

