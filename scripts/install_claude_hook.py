"""Install or remove the Dynamic Island PreToolUse hook for Claude Code.

Writes ``<claude config dir>/settings.json`` idempotently, preserving every
other setting and hook, with a timestamped backup before each real change.
Current schema: https://code.claude.com/docs/en/hooks (PreToolUse groups).

    python scripts/install_claude_hook.py
    python scripts/install_claude_hook.py --remove
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

HOOK_NAME = "claude_approval_hook.py"
HOOK_TIMEOUT_S = 60  # above the hook's 50 s network budget
FROZEN_MESSAGE = (
    "L'installazione dell'hook non \u00e8 disponibile nella build pacchettizzata."
)


class SettingsError(ValueError):
    pass


def claude_dir() -> Path:
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    if override:
        return Path(os.path.expanduser(override))
    return Path(os.path.expanduser("~")) / ".claude"


def settings_path() -> Path:
    return claude_dir() / "settings.json"


def hook_script() -> Path:
    return Path(__file__).resolve().parent / HOOK_NAME


def _console_python(executable: Path) -> Path:
    """pythonw.exe has no stdio, so the hook must run under python.exe."""
    executable = Path(executable)
    if executable.name.lower() == "pythonw.exe":
        sibling = executable.with_name("python.exe")
        if sibling.is_file():
            return sibling
    return executable


def python_executable() -> Path:
    if getattr(sys, "frozen", False):
        raise SettingsError(FROZEN_MESSAGE)
    return _console_python(Path(sys.executable).resolve())


def hook_command() -> str:
    """Console interpreter used by the hook (kept for callers and tests)."""
    return str(python_executable())


def hook_args() -> list[str]:
    return [str(hook_script())]


def hook_entry() -> dict:
    return {
        "type": "command",
        "command": hook_command(),
        "args": hook_args(),
        "timeout": HOOK_TIMEOUT_S,
        "onFailure": "continue",
    }


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise SettingsError(f"cannot read {path}: {exc}") from exc
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SettingsError(f"{path} is not valid JSON; not touching it") from exc
    if not isinstance(data, dict):
        raise SettingsError(f"{path} is not a JSON object; not touching it")
    return data


def _is_ours(hook) -> bool:
    if not isinstance(hook, dict):
        return False
    command = str(hook.get("command") or "")
    args = hook.get("args")
    joined = " ".join(str(arg) for arg in args) if isinstance(args, list) else ""
    return HOOK_NAME in command or HOOK_NAME in joined


def _pre_hooks(data: dict) -> list:
    """Return the PreToolUse list, validating the surrounding shape."""
    hooks = data.get("hooks")
    if hooks is None:
        return []
    if not isinstance(hooks, dict):
        raise SettingsError("settings 'hooks' is not an object; not touching it")
    groups = hooks.get("PreToolUse")
    if groups is None:
        return []
    if not isinstance(groups, list):
        raise SettingsError("settings 'hooks.PreToolUse' is not a list; not touching it")
    return groups


def _install_into(data: dict) -> bool:
    groups = _pre_hooks(data)
    entry = hook_entry()
    found = False
    changed = False
    for group in groups:
        if not isinstance(group, dict):
            continue
        hooks = group.get("hooks")
        if not isinstance(hooks, list):
            continue
        kept: list = []
        for hook in hooks:
            if not _is_ours(hook):
                kept.append(hook)
                continue
            if found:
                changed = True  # duplicate entry: keep only the first
                continue
            found = True
            if hook.get("command") != entry["command"]:
                hook["command"] = entry["command"]
                changed = True
            if hook.get("args") != entry["args"]:
                hook["args"] = list(entry["args"])
                changed = True
            if hook.get("timeout") != HOOK_TIMEOUT_S:
                hook["timeout"] = HOOK_TIMEOUT_S
                changed = True
            if hook.get("onFailure") != "continue":
                hook["onFailure"] = "continue"
                changed = True
            kept.append(hook)
        if changed and len(kept) != len(hooks):
            group["hooks"] = kept
    if found:
        data["hooks"]["PreToolUse"] = [
            group for group in groups
            if not (isinstance(group, dict) and isinstance(group.get("hooks"), list)
                    and not group.get("hooks"))
        ]
        return changed
    groups.append({"matcher": "*", "hooks": [entry]})
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
        data["hooks"] = hooks
    hooks["PreToolUse"] = groups
    return True


def _remove_from(data: dict) -> bool:
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return False
    groups = hooks.get("PreToolUse")
    if not isinstance(groups, list):
        return False
    kept: list = []
    changed = False
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            kept.append(group)
            continue
        rest = [hook for hook in group["hooks"] if not _is_ours(hook)]
        if len(rest) != len(group["hooks"]):
            changed = True
        if rest:
            clean = dict(group)
            clean["hooks"] = rest
            kept.append(clean)
    if not changed:
        return False
    if kept:
        hooks["PreToolUse"] = kept
    else:
        hooks.pop("PreToolUse", None)
        if not hooks:
            data.pop("hooks", None)
    return True


def _write(data: dict, path: Path) -> Path | None:
    backup = None
    mode = None
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            try:
                mode = path.stat().st_mode
            except OSError:
                mode = None
            stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1_000_000_000:09d}"
            backup = path.with_name(f"{path.name}.bak-{stamp}")
            shutil.copy2(path, backup)
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        if mode is not None:
            try:
                os.chmod(tmp, mode)
            except OSError:
                pass
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return backup


def install(path: Path | None = None) -> int:
    path = path or settings_path()
    data = _load(path)
    if not _install_into(data):
        print(f"Dynamic Island hook already installed in {path}")
        return 0
    backup = _write(data, path)
    print(f"Installed Dynamic Island hook in {path}")
    if backup:
        print(f"Backup: {backup}")
    return 0


def uninstall(path: Path | None = None) -> int:
    path = path or settings_path()
    data = _load(path)
    if not _remove_from(data):
        print(f"Dynamic Island hook not present in {path}")
        return 0
    backup = _write(data, path)
    print(f"Removed Dynamic Island hook from {path}")
    if backup:
        print(f"Backup: {backup}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remove", action="store_true",
                        help="remove only the Dynamic Island hook entry")
    args = parser.parse_args(argv)
    try:
        return uninstall() if args.remove else install()
    except SettingsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
