"""Claude Code PreToolUse hook: ask the Dynamic Island before a tool runs.

Reads the hook JSON from stdin, POSTs a short summary to the local approval
server, and prints Claude's hook decision. Any failure falls back to "ask", so
the normal terminal permission prompt still happens. Exit code is always 0.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_PORT = 8766
DEFAULT_BUDGET_S = 50.0
MAX_SUMMARY = 200
MAX_DETAILS = 1000
ENDPOINT_ENV = "DYNAMIC_ISLAND_APPROVAL_URL"
TOKEN_ENV = "DYNAMIC_ISLAND_APPROVAL_TOKEN"
TOKEN_FILE_ENV = "DYNAMIC_ISLAND_APPROVAL_TOKEN_FILE"
DATA_DIR_ENV = "DYNAMIC_ISLAND_DATA_DIR"
BUDGET_ENV = "DYNAMIC_ISLAND_APPROVAL_TIMEOUT"
TOKEN_HEADER = "X-Approval-Token"
TIMEOUT_HEADER = "X-Approval-Timeout"

_SHELL_TOOLS = {"bash", "shell", "localshell", "powershell"}
_WEB_TOOLS = {"webfetch", "web_fetch"}


def data_dir() -> Path:
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA") or Path.home()) / "DynamicIsland"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "dynamic-island"


def token_path() -> Path:
    override = os.environ.get(TOKEN_FILE_ENV)
    return Path(override) if override else data_dir() / "approvals.token"


def read_token() -> str:
    env = os.environ.get(TOKEN_ENV)
    if env:
        return env.strip()
    try:
        return token_path().read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def endpoint_url() -> str:
    raw = (os.environ.get(ENDPOINT_ENV) or "").strip()
    if not raw:
        raw = discovery_url()
    if not raw:
        return f"http://127.0.0.1:{DEFAULT_PORT}"
    if "://" not in raw:
        raw = "http://" + raw
    return raw.rstrip("/")


def discovery_url() -> str:
    """URL published by the running island, before any stale default port."""
    folder = data_dir()
    for name in ("approvals.url", "approvals.json"):
        try:
            raw = (folder / name).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            continue
        if name.endswith(".json"):
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            raw = str(data.get("url") or data.get("endpoint") or "") if isinstance(
                data, dict) else ""
        if raw:
            return raw
    return ""


def budget_s() -> float:
    try:
        value = float(os.environ.get(BUDGET_ENV, DEFAULT_BUDGET_S))
    except (TypeError, ValueError):
        value = DEFAULT_BUDGET_S
    return max(1.0, min(55.0, value))


def _clip(text, limit: int = MAX_SUMMARY) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "\u2026"


def _first_line(text) -> str:
    lines = str(text).splitlines()
    return lines[0] if lines else ""


def _clip_details(text, limit: int = MAX_DETAILS) -> str:
    """Keep line breaks: the approval dialog must show the real input."""
    value = str(text or "").strip()
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "\u2026"


def summarize(tool_name, tool_input) -> str:
    """Short human label from tool_input; never the whole payload."""
    if not isinstance(tool_input, dict):
        return ""
    low = str(tool_name or "").lower()
    if low in _SHELL_TOOLS:
        value = tool_input.get("command")
        if isinstance(value, str) and value.strip():
            return _clip(value)
    if low in _WEB_TOOLS:
        value = tool_input.get("url")
        if isinstance(value, str) and value.strip():
            return _clip(urllib.parse.urlsplit(value).netloc or value)
    for key in ("file_path", "filePath", "path", "notebook_path", "query",
                "description", "url", "prompt", "command"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return _clip(_first_line(value))
    for value in tool_input.values():
        if isinstance(value, str) and value.strip():
            return _clip(_first_line(value))
    return ""


def details_of(tool_name, tool_input) -> str:
    """Full tool input for the dialog; shell commands keep their newlines."""
    if not isinstance(tool_input, dict):
        return ""
    low = str(tool_name or "").lower()
    if low in _SHELL_TOOLS:
        value = tool_input.get("command")
        if isinstance(value, str) and value.strip():
            return _clip_details(value)
    try:
        text = json.dumps(tool_input, ensure_ascii=False, indent=2, sort_keys=True)
    except (TypeError, ValueError):
        text = str(tool_input)
    return _clip_details(text)


def build_output(decision: str, reason: str) -> dict:
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": reason,
    }}


def _ask(reason: str) -> dict:
    return build_output("ask", reason)


def _post(endpoint: str, token: str, payload: dict, timeout: float) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        endpoint + "/request",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            TOKEN_HEADER: token,
            TIMEOUT_HEADER: str(max(1, int(timeout) - 1)),
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(64 * 1024)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("invalid approval response")
    return data


def decide(payload: dict, *, post=_post, endpoint: str | None = None,
           token: str | None = None, timeout: float | None = None) -> dict:
    """Map the server decision to Claude's hook output; failures become ask."""
    tok = read_token() if token is None else token
    if not tok:
        return _ask("Dynamic Island approval token missing; use the normal prompt.")
    timeout = budget_s() if timeout is None else timeout
    try:
        data = post(endpoint or endpoint_url(), tok, payload, timeout)
        if not isinstance(data, dict):
            raise ValueError("invalid approval response")
    except Exception:
        return _ask("Dynamic Island is not reachable; use the normal prompt.")
    decision = str(data.get("decision") or "")
    reason = str(data.get("reason") or "")
    if decision == "allow":
        return build_output("allow", reason or "Approved in Dynamic Island.")
    if decision == "deny":
        return build_output("deny", reason or "Denied in Dynamic Island.")
    return _ask("Dynamic Island gave no decision; use the normal prompt.")


def main() -> int:
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else None
    except Exception:
        data = None
    if not isinstance(data, dict):
        result = _ask("Invalid hook input; use the normal prompt.")
    else:
        tool = str(data.get("tool_name") or "tool")[:80]
        payload = {
            "source": "claude",
            "tool": tool,
            "summary": summarize(tool, data.get("tool_input")),
            "details": details_of(tool, data.get("tool_input")),
            "cwd": str(data.get("cwd") or "")[:500],
        }
        try:
            result = decide(payload)
        except Exception:
            result = _ask("Dynamic Island hook failed; use the normal prompt.")
    try:
        sys.stdout.write(json.dumps(result))
        sys.stdout.flush()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
