from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import config

PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
CREATE_NO_WINDOW = 0x08000000


def _startup_dir() -> Path:
    appdata = Path(os.environ.get("APPDATA") or Path.home())
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def shortcut_path() -> Path:
    return _startup_dir() / "Dynamic Island.lnk"


def is_enabled() -> bool:
    try:
        return shortcut_path().exists()
    except OSError:
        return False


def _pythonw() -> Path:
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        candidate = exe.with_name("pythonw.exe")
        if candidate.exists():
            return candidate
    if exe.name.lower() == "pythonw.exe":
        return exe
    candidate = config.ROOT / ".venv" / "Scripts" / "pythonw.exe"
    return candidate if candidate.exists() else exe


def _ps_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def set_enabled(enabled: bool) -> bool:
    path = shortcut_path()
    if not enabled:
        try:
            path.unlink(missing_ok=True)
            return True
        except OSError:
            return False

    target = _pythonw()
    if not target.exists():
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False

    script = f"""
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut({_ps_quote(str(path))})
$sc.TargetPath = {_ps_quote(str(target))}
$sc.Arguments = '-m dynamic_island'
$sc.WorkingDirectory = {_ps_quote(str(config.ROOT))}
$sc.WindowStyle = 7
$sc.Description = 'Dynamic Island for Windows'
$sc.Save()
"""
    try:
        result = subprocess.run(
            [PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-Command", script],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=15, creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return False
    return result.returncode == 0 and path.exists()


def ensure() -> bool:
    if is_enabled():
        return True
    return set_enabled(True)
