from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import config, platform

PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
CREATE_NO_WINDOW = platform.CREATE_NO_WINDOW


def _startup_dir() -> Path:
    if platform.IS_WINDOWS:
        appdata = Path(os.environ.get("APPDATA") or Path.home())
        return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "autostart"


def shortcut_path() -> Path:
    if platform.IS_WINDOWS:
        return _startup_dir() / "Dynamic Island.lnk"
    return _startup_dir() / "dynamic-island.desktop"


def is_enabled() -> bool:
    path = shortcut_path()
    try:
        if not path.exists():
            return False
        if platform.IS_WINDOWS:
            return True
        text = path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            if line.strip().lower() == "x-gnome-autostart-enabled=false":
                return False
        return True
    except OSError:
        return False


def _pythonw() -> Path:
    if platform.IS_WINDOWS:
        exe = Path(sys.executable)
        if exe.name.lower() == "python.exe":
            candidate = exe.with_name("pythonw.exe")
            if candidate.exists():
                return candidate
        if exe.name.lower() == "pythonw.exe":
            return exe
        candidate = config.ROOT / ".venv" / "Scripts" / "pythonw.exe"
        return candidate if candidate.exists() else exe
    candidate = config.ROOT / ".venv" / "bin" / "python"
    return candidate if candidate.exists() else Path(sys.executable)


def _ps_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _desktop_escape(value) -> str:
    return str(value).replace("\\", "\\\\").replace("%", "%%")


def _set_enabled_linux(enabled: bool) -> bool:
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
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Dynamic Island\n"
        "Comment=Dynamic Island per il desktop\n"
        f"Exec=\"{_desktop_escape(target)}\" -m dynamic_island\n"
        f"Path={_desktop_escape(config.ROOT)}\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )
    try:
        path.write_text(content, encoding="utf-8")
    except OSError:
        return False
    return path.exists()


def set_enabled(enabled: bool) -> bool:
    if platform.IS_LINUX:
        return _set_enabled_linux(enabled)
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
