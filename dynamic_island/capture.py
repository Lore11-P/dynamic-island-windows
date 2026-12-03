"""Screen capture, Windows OCR and desktop recording helpers.

Screenshot works on every platform Qt supports. OCR needs Windows.Media.Ocr
and recording needs ffmpeg + gdigrab; both degrade to None/False when missing.
The blocking calls (ocr_image, stop_recording) are meant to run off the GUI
thread: this module never pumps Qt events or touches widgets.
"""
from __future__ import annotations

import asyncio
import atexit
import ctypes
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from decimal import InvalidOperation
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QCursor, QGuiApplication, QImageReader, QScreen

from . import platform

# OCR reads the whole image before decoding: keep both caps before that step.
MAX_OCR_BYTES = 64 * 1024 * 1024
MAX_OCR_PIXELS = 32_000_000
_STARTUP_GRACE_S = 0.08

_ocr_engine = None
_ocr_checked = False
_ocr_lock = threading.Lock()

_process: subprocess.Popen | None = None
_process_path: Path | None = None
_MAX_RECORDING_SIZE = "2G"

# Windows Job Object: closing the handle (normal exit or crash) kills ffmpeg.
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_job = None
_job_lock = threading.Lock()


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _job_attach(process) -> bool:
    """Put a child in the shared kill-on-close Job Object; False on non-Windows."""
    if not platform.IS_WINDOWS:
        return False
    handle = getattr(process, "_handle", None)
    if not handle:
        return False
    global _job
    with _job_lock:
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
            kernel32.CreateJobObjectW.restype = ctypes.c_void_p
            if _job is None:
                job = kernel32.CreateJobObjectW(None, None)
                if not job:
                    return False
                info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
                info.BasicLimitInformation.LimitFlags = (
                    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
                kernel32.SetInformationJobObject.argtypes = [
                    ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
                kernel32.SetInformationJobObject.restype = ctypes.c_bool
                ok = kernel32.SetInformationJobObject(
                    job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                    ctypes.byref(info), ctypes.sizeof(info))
                if not ok:
                    kernel32.CloseHandle(job)
                    return False
                _job = job
            kernel32.AssignProcessToJobObject.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p]
            kernel32.AssignProcessToJobObject.restype = ctypes.c_bool
            return bool(kernel32.AssignProcessToJobObject(
                _job, ctypes.c_void_p(int(handle))))
        except Exception:
            return False


def _job_close() -> None:
    """Close the job; every attached ffmpeg is terminated with it."""
    global _job
    with _job_lock:
        job, _job = _job, None
    if not job:
        return
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.CloseHandle(job)
    except Exception:
        pass


atexit.register(_job_close)


# --------------------------------------------------------------------- paths
def _known_dir(location, fallback: str) -> Path:
    value = QStandardPaths.writableLocation(location)
    return Path(value) if value else Path.home() / fallback


def _pictures_dir() -> Path:
    location = QStandardPaths.StandardLocation.PicturesLocation
    return _known_dir(location, "Pictures") / "DynamicIsland"


def _videos_dir() -> Path:
    location = QStandardPaths.StandardLocation.MoviesLocation
    return _known_dir(location, "Videos") / "DynamicIsland"


def _temp_dir() -> Path:
    return Path(tempfile.gettempdir()) / "DynamicIsland"


def _unique_path(directory: Path, prefix: str, suffix: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = directory / f"{prefix}-{stamp}{suffix}"
    counter = 2
    while path.exists():
        path = directory / f"{prefix}-{stamp}-{counter}{suffix}"
        counter += 1
    return path


# ---------------------------------------------------------------- screenshot
def screenshot(screen: QScreen | None = None, dest_dir: str | Path | None = None) -> Path | None:
    """Grab the screen under the cursor (or the primary one) and save a PNG.

    Callers hide the island before calling this. Without ``dest_dir`` the file
    goes to Pictures/DynamicIsland, falling back to the temp folder.
    """
    if QGuiApplication.instance() is None:
        return None
    target = screen
    if target is None:
        target = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    if target is None:
        return None
    try:
        pixmap = target.grabWindow(0)
    except Exception:
        return None
    if pixmap.isNull():
        return None
    directories = [Path(dest_dir)] if dest_dir is not None else [_pictures_dir(), _temp_dir()]
    for directory in directories:
        try:
            path = _unique_path(directory, "Screenshot", ".png")
            if pixmap.save(str(path), "PNG"):
                return path
        except (OSError, RuntimeError):
            continue
    return None


# ----------------------------------------------------------------------- OCR
def _init_apartment() -> None:
    """WinRT needs COM on the calling thread; Qt already initialised it on GUI."""
    try:
        import winrt.runtime
        try:
            winrt.runtime.init_apartment(winrt.runtime.ApartmentType.MULTI_THREADED)
        except OSError:
            pass
    except Exception:
        pass


def _default_engine():
    global _ocr_engine, _ocr_checked
    if _ocr_checked:
        return _ocr_engine
    with _ocr_lock:
        if not _ocr_checked:
            try:
                _init_apartment()
                from winrt.windows.media.ocr import OcrEngine
                _ocr_engine = OcrEngine.try_create_from_user_profile_languages()
            except Exception:
                _ocr_engine = None
            _ocr_checked = True
    return _ocr_engine


def ocr_available() -> bool:
    if not platform.IS_WINDOWS:
        return False
    return _default_engine() is not None


def _engine_for(lang: str | None):
    if lang:
        try:
            from winrt.windows.globalization import Language
            from winrt.windows.media.ocr import OcrEngine
            engine = OcrEngine.try_create_from_language(Language(lang))
            if engine is not None:
                return engine
        except Exception:
            pass
    return _default_engine()


async def _recognize(data: bytes, lang: str | None) -> str | None:
    _init_apartment()
    engine = _engine_for(lang)
    if engine is None:
        return None
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    try:
        writer.write_bytes(data)
        await writer.store_async()
        await writer.flush_async()
        stream.seek(0)
        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()
        result = await engine.recognize_async(bitmap)
        text = "\n".join(line.text for line in result.lines if line.text)
        return text or None
    finally:
        stream.close()


def ocr_image(path: str | Path, lang: str | None = None) -> str | None:
    """Blocking OCR of a PNG/JPEG file; join recognised lines with newlines."""
    if not platform.IS_WINDOWS:
        return None
    try:
        target = Path(path)
        size = target.stat().st_size
    except (OSError, TypeError):
        return None
    if size <= 0 or size > MAX_OCR_BYTES:
        return None
    try:
        dimensions = QImageReader(str(target)).size()
        if dimensions.isValid() and dimensions.width() * dimensions.height() > MAX_OCR_PIXELS:
            return None
    except Exception:
        pass
    try:
        data = target.read_bytes()
    except OSError:
        return None
    if not data:
        return None
    try:
        return asyncio.run(_recognize(data, lang))
    except Exception:
        return None


# ------------------------------------------------------------------ recording
def _ffmpeg_path() -> str | None:
    """Single lookup point so tests can replace the executable."""
    return shutil.which("ffmpeg")


def ffmpeg_available() -> bool:
    return _ffmpeg_path() is not None


def recording() -> bool:
    return _process is not None and _process.poll() is None


def _recording_command(ffmpeg: str, path: Path, fps: int) -> list[str]:
    try:
        speed = max(1, min(int(fps), 120))
    except (TypeError, ValueError, OverflowError, InvalidOperation):
        speed = 30
    return [
        ffmpeg, "-y", "-f", "gdigrab", "-framerate", str(speed), "-i", "desktop",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-fs", _MAX_RECORDING_SIZE, str(path),
    ]


def start_recording(path: str | Path | None = None, fps: int = 30,
                    audio: bool = False) -> Path | None:
    """Start ffmpeg gdigrab and return the output path, or None on failure."""
    global _process, _process_path
    if not platform.IS_WINDOWS or not ffmpeg_available():
        return None
    if _process is not None:
        if _process.poll() is None:
            return None
        _process = None
        _process_path = None
    if path is None:
        target = None
        for directory in (_videos_dir(), _temp_dir()):
            try:
                target = _unique_path(directory, "Recording", ".mp4")
                break
            except OSError:
                continue
        if target is None:
            return None
    else:
        target = Path(path)
        if target.suffix.lower() != ".mp4":
            target = target.with_suffix(".mp4")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
        # Never -y over user data: an explicit existing target is refused.
        if target.exists():
            return None
    # shortcut: gdigrab records video only; audio=True (cfg.record_audio) is
    # accepted but ignored until a capture device is chosen in settings.
    ffmpeg = _ffmpeg_path()
    if ffmpeg is None:
        return None
    try:
        process = subprocess.Popen(
            _recording_command(ffmpeg, target, fps),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=platform.CREATE_NO_WINDOW,
        )
    except Exception:
        return None
    _job_attach(process)
    deadline = time.monotonic() + _STARTUP_GRACE_S
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    if process.poll() is not None:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    _process = process
    _process_path = target
    return target


def _finished_file(path: Path | None) -> Path | None:
    if path is None:
        return None
    try:
        if path.is_file() and path.stat().st_size > 0:
            return path
    except OSError:
        pass
    return None


def _discard_partial(path: Path | None) -> None:
    # The recording path is always new (an existing explicit target is refused),
    # so a partial file here belongs to this recording only.
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def stop_recording() -> Path | None:
    """Ask ffmpeg to finish (q), then terminate/kill; return a non-empty file."""
    global _process, _process_path
    process, path = _process, _process_path
    _process = None
    _process_path = None
    if process is None:
        return None

    # ffmpeg may have exited on its own before we write 'q'.
    try:
        code = process.poll()
    except (OSError, ValueError, OverflowError, InvalidOperation):
        code = None
    if code is not None:
        if code == 0:
            finished = _finished_file(path)
            if finished is None:
                _discard_partial(path)
            return finished
        _discard_partial(path)
        return None

    graceful = False
    code = None
    try:
        if process.stdin is not None:
            try:
                process.stdin.write(b"q")
                process.stdin.flush()
                graceful = True
            except (OSError, ValueError, OverflowError, InvalidOperation):
                graceful = False
        if graceful:
            try:
                code = process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                graceful = False
        if not graceful:
            try:
                process.terminate()
            except Exception:
                pass
            try:
                process.wait(timeout=1)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    process.kill()
                except Exception:
                    pass
                try:
                    process.wait(timeout=1)
                except (subprocess.TimeoutExpired, OSError):
                    pass
    except (OSError, ValueError, OverflowError, InvalidOperation):
        graceful = False

    if graceful and code == 0:
        finished = _finished_file(path)
        if finished is not None:
            return finished
        _discard_partial(path)
        return None
    _discard_partial(path)
    return None
