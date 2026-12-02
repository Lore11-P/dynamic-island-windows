from __future__ import annotations

import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

IS_WINDOWS = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


def config_dir() -> Path:
    if IS_WINDOWS:
        return Path(os.environ.get("APPDATA") or Path.home()) / "DynamicIsland"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "dynamic-island"


def local_data_dir() -> Path:
    """Private-ish app data (clipboard history) outside roaming profiles."""
    if IS_WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "DynamicIsland"
    base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "dynamic-island"


def downloads_dir() -> Path:
    if IS_WINDOWS:
        return Path.home() / "Downloads"
    try:
        out = subprocess.run(
            ["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=2
        )
        path = Path(out.stdout.strip())
        if out.returncode == 0 and path.is_dir():
            return path
    except Exception:
        pass
    for name in ("Downloads", "Scaricati"):
        path = Path.home() / name
        if path.is_dir():
            return path
    return Path.home() / "Downloads"


def browser_roots() -> list[Path]:
    home = Path.home()
    if IS_WINDOWS:
        local = Path(os.environ.get("LOCALAPPDATA") or home)
        return [
            local / "Google" / "Chrome" / "User Data",
            local / "Microsoft" / "Edge" / "User Data",
            local / "BraveSoftware" / "Brave-Browser" / "User Data",
        ]
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config"))
    return [
        base / "google-chrome",
        base / "chromium",
        base / "microsoft-edge",
        base / "BraveSoftware" / "Brave-Browser",
    ]


def steam_roots() -> list[Path]:
    home = Path.home()
    if IS_WINDOWS:
        return [
            Path(base) / "Steam"
            for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"))
            if base
        ]
    return [
        home / ".steam" / "steam",
        home / ".steam" / "root",
        home / ".local" / "share" / "Steam",
        home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
        home / "snap" / "steam" / "common" / ".local" / "share" / "Steam",
    ]


_x11_lib = None
_x11_display = None
_x11_root = None


def _mouse_x11() -> bool:
    global _x11_lib, _x11_display, _x11_root
    if _x11_display is None:
        if not os.environ.get("DISPLAY"):
            _x11_display = 0
            return False
        try:
            import ctypes
            lib = ctypes.CDLL("libX11.so.6")
            lib.XOpenDisplay.restype = ctypes.c_void_p
            lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
            display = lib.XOpenDisplay(None)
            if not display:
                _x11_display = 0
                return False
            lib.XDefaultRootWindow.restype = ctypes.c_ulong
            lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            _x11_lib = lib
            _x11_display = display
            _x11_root = ctypes.c_ulong(lib.XDefaultRootWindow(display))
        except Exception:
            _x11_display = 0
            return False
    if not _x11_display:
        return False
    try:
        import ctypes
        root_return = ctypes.c_ulong(0)
        child = ctypes.c_ulong(0)
        root_x = ctypes.c_int(0)
        root_y = ctypes.c_int(0)
        win_x = ctypes.c_int(0)
        win_y = ctypes.c_int(0)
        mask = ctypes.c_uint(0)
        ok = _x11_lib.XQueryPointer(
            ctypes.c_void_p(_x11_display), _x11_root,
            ctypes.byref(root_return), ctypes.byref(child),
            ctypes.byref(root_x), ctypes.byref(root_y),
            ctypes.byref(win_x), ctypes.byref(win_y), ctypes.byref(mask),
        )
        if not ok:
            return False
        return bool(mask.value & ((1 << 8) | (1 << 10)))
    except Exception:
        return False


def boot_time() -> float:
    if IS_WINDOWS:
        try:
            import ctypes
            return time.time() - float(ctypes.windll.kernel32.GetTickCount64()) / 1000.0
        except Exception:
            return 0.0
    try:
        with open("/proc/uptime", encoding="ascii") as handle:
            return time.time() - float(handle.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0


def mouse_buttons_down() -> bool:
    if IS_LINUX:
        return _mouse_x11()
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        return bool((user32.GetAsyncKeyState(0x01) & 0x8000)
                    or (user32.GetAsyncKeyState(0x02) & 0x8000))
    except Exception:
        return False


def fullscreen_active() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        value = ctypes.c_int(0)
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(value))
        return int(value.value) in (3, 4)
    except Exception:
        return False


def open_path(path: str | Path) -> None:
    target = str(path)
    try:
        if IS_WINDOWS:
            os.startfile(target)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(
                ["xdg-open", target],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except Exception:
        pass


def open_url(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:
        pass


def cpu_name() -> str:
    if IS_WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                return str(winreg.QueryValueEx(key, "ProcessorNameString")[0])
        except Exception:
            return ""
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return ""
