"""Self-check for capture: screenshots, OCR, ffmpeg recording (all offline).

Offscreen only: screenshots go to a temp dir, OCR is skipped when the engine
is missing, and recording uses a fake Popen so no ffmpeg process is started.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from dynamic_island import capture  # noqa: E402

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def check_ffmpeg_detection() -> None:
    assert capture.ffmpeg_available() == bool(shutil.which("ffmpeg"))
    print("ffmpeg detection ok")


def check_screenshot() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        first = capture.screenshot(dest_dir=tmp)
        assert first is not None, "screenshot failed under offscreen"
        assert first.parent == Path(tmp), first
        assert first.name.startswith("Screenshot-") and first.suffix == ".png", first
        assert len(first.name) == len("Screenshot-YYYYMMDD-HHMMSS.png"), first.name
        assert first.read_bytes()[:8] == PNG_MAGIC, "not a PNG"

        second = capture.screenshot(dest_dir=tmp)
        assert second is not None and second != first, "unique suffix missing"

        explicit = capture.screenshot(
            screen=QApplication.primaryScreen(), dest_dir=tmp)
        assert explicit is not None and explicit.read_bytes()[:8] == PNG_MAGIC
    print("screenshot ok")


def _text_image(path: Path) -> None:
    # Qt's offscreen plugin has no fonts (text renders as boxes), so the OCR
    # fixture is drawn with Pillow's scalable default font.
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1000, 240), "white")
    draw = ImageDraw.Draw(image)
    draw.text((40, 70), "HELLO DYNAMIC ISLAND 123", fill="black",
              font=ImageFont.load_default(size=72))
    image.save(path, "PNG")


def check_ocr() -> None:
    available = capture.ocr_available()
    assert isinstance(available, bool)
    assert capture.ocr_image(Path(tempfile.gettempdir()) / "missing-capture.png") is None

    with tempfile.TemporaryDirectory() as tmp:
        image = Path(tmp) / "ocr.png"
        _text_image(image)
        text = capture.ocr_image(image)
        if not available:
            print("ocr unavailable, call skipped")
            return
        assert text is not None, "OCR returned nothing for a clear image"
        assert "HELLO" in text.upper(), text
        assert "\n" not in text, "single line should not gain a newline"

        result: dict[str, str | None] = {}

        def run() -> None:
            result["text"] = capture.ocr_image(image)

        worker = threading.Thread(target=run, name="ocr-check")
        worker.start()
        worker.join(30)
        assert not worker.is_alive(), "OCR hung in a worker thread"
        assert result.get("text") and "HELLO" in result["text"].upper()
    print("ocr ok")


def check_ocr_limits() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        oversized = Path(tmp) / "oversized.png"
        oversized.write_bytes(PNG_MAGIC)
        with oversized.open("r+b") as handle:
            handle.truncate(capture.MAX_OCR_BYTES + 1)
        assert capture.ocr_image(oversized) is None, "64 MB cap not enforced"

        from PIL import Image

        huge = Path(tmp) / "huge.png"
        side = 6000  # 36 MP > 32 MP cap, but a tiny file on disk
        Image.new("1", (side, side), 1).save(huge, "PNG")
        assert huge.stat().st_size < capture.MAX_OCR_BYTES
        assert capture.ocr_image(huge) is None, "pixel cap not enforced"

        corrupt = Path(tmp) / "corrupt.png"
        corrupt.write_bytes(PNG_MAGIC + b"junk")
        assert capture.ocr_image(corrupt) is None
    print("ocr limits ok")


class _FakeStdin:
    def __init__(self) -> None:
        self.data = b""

    def write(self, data: bytes) -> None:
        self.data += data

    def flush(self) -> None:
        pass


class _FakePopen:
    instances: list[_FakePopen] = []

    def __init__(self, args, **kwargs):
        self.args = list(args)
        self.kwargs = kwargs
        self.stdin = _FakeStdin()
        self.returncode = None
        self.terminated = False
        self.killed = False
        self._path = Path(args[-1])
        self._finished = False
        _FakePopen.instances.append(self)

    def poll(self):
        return self.returncode

    def _finish(self) -> None:
        if not self._finished:
            self._path.write_bytes(b"\x00\x00\x00\x18ftypmp42")
            self.returncode = 0
            self._finished = True

    def wait(self, timeout=None):
        self._finish()
        return 0

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True
        self._finish()


class _StubbornPopen(_FakePopen):
    def wait(self, timeout=None):
        if not self.terminated and not self.killed:
            raise subprocess.TimeoutExpired(self.args, timeout)
        self._finish()
        return 0


class _FakeSubprocess:
    PIPE = subprocess.PIPE
    DEVNULL = subprocess.DEVNULL
    TimeoutExpired = subprocess.TimeoutExpired
    Popen = _FakePopen


def _patch_recording(popen) -> tuple:
    class _Subprocess(_FakeSubprocess):
        Popen = popen

    original = (capture.subprocess, capture.ffmpeg_available, capture._ffmpeg_path,
                capture.platform.IS_WINDOWS, capture._STARTUP_GRACE_S)
    capture.subprocess = _Subprocess
    capture.ffmpeg_available = lambda: True
    capture._ffmpeg_path = lambda: "ffmpeg"
    capture.platform.IS_WINDOWS = True
    capture._STARTUP_GRACE_S = 0.0
    return original


def _restore_recording(original: tuple) -> None:
    capture._process = None
    capture._process_path = None
    (capture.subprocess, capture.ffmpeg_available, capture._ffmpeg_path,
     capture.platform.IS_WINDOWS, capture._STARTUP_GRACE_S) = original


def check_job_object() -> None:
    assert callable(capture._job_attach) and callable(capture._job_close)
    assert capture._job_attach(object()) is False, "fake process was attached"
    if not capture.platform.IS_WINDOWS:
        assert capture._job_attach(None) is False
        capture._job_close()  # non-Windows no-op
    print("job object ok")


def check_recording_command() -> None:
    args = capture._recording_command("ffmpeg", Path("out.mp4"), 25)
    assert args[0] == "ffmpeg" and args[-1] == "out.mp4"
    assert args[1] == "-y", args
    assert args[2:4] == ["-f", "gdigrab"], args
    assert args[args.index("-fs") + 1] == capture._MAX_RECORDING_SIZE, args
    assert args[args.index("-framerate") + 1] == "25"
    assert args[args.index("-i") + 1] == "desktop"
    assert args[args.index("-c:v") + 1] == "libx264"
    assert args[args.index("-preset") + 1] == "ultrafast"
    assert args[args.index("-pix_fmt") + 1] == "yuv420p"
    clamped = capture._recording_command("ffmpeg", Path("x.mp4"), 0)
    assert clamped[clamped.index("-framerate") + 1] == "1"
    infinite = capture._recording_command("ffmpeg", Path("x.mp4"), float("inf"))
    assert infinite[infinite.index("-framerate") + 1] == "30"
    from decimal import Decimal
    for weird in (Decimal("NaN"), None, "fast"):
        rendered = capture._recording_command("ffmpeg", Path("x.mp4"), weird)
        assert rendered[rendered.index("-framerate") + 1] == "30", weird
    print("recording command ok")


def check_recording_start_stop() -> None:
    assert capture.recording() is False
    assert capture.stop_recording() is None
    _FakePopen.instances.clear()
    original = _patch_recording(_FakePopen)
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "recording.mp4"
        try:
            started = capture.start_recording(target, fps=24)
            assert started == target, started
            assert capture.recording() is True
            process = _FakePopen.instances[-1]
            assert process.kwargs["creationflags"] == capture.platform.CREATE_NO_WINDOW
            assert "-y" in process.args
            assert capture.start_recording(Path(tmp) / "second.mp4") is None

            stopped = capture.stop_recording()
            assert stopped == target, stopped
            assert process.stdin.data == b"q", process.stdin.data
            assert target.stat().st_size > 0
            assert capture.recording() is False
        finally:
            _restore_recording(original)
    print("recording start/stop ok")


def check_recording_paths() -> None:
    _FakePopen.instances.clear()
    original = _patch_recording(_FakePopen)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            bare = capture.start_recording(Path(tmp) / "clip")
            assert bare == Path(tmp) / "clip.mp4", bare
            assert capture.stop_recording() == bare
            other = capture.start_recording(Path(tmp) / "other.mkv")
            assert other == Path(tmp) / "other.mp4", other
            assert capture.stop_recording() == other

            # An explicit target that already exists is refused, never -y'd.
            before = bare.read_bytes()
            assert capture.start_recording(bare) is None
            assert bare.read_bytes() == before, "pre-existing target was overwritten"
        finally:
            _restore_recording(original)
    print("recording path normalization ok")


def check_recording_exit_states() -> None:
    _FakePopen.instances.clear()
    original = _patch_recording(_FakePopen)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            target = Path(tmp) / "exited.mp4"
            assert capture.start_recording(target) == target
            process = _FakePopen.instances[-1]
            process.returncode = 0
            target.write_bytes(b"complete")
            assert capture.stop_recording() == target, \
                "complete file was discarded after ffmpeg exited 0"

            target = Path(tmp) / "failed.mp4"
            assert capture.start_recording(target) == target
            process = _FakePopen.instances[-1]
            process.returncode = 1
            target.write_bytes(b"partial")
            assert capture.stop_recording() is None, "non-zero exit reported success"
            assert not target.exists(), "corrupt partial kept after non-zero exit"
        finally:
            _restore_recording(original)
    print("recording exit states ok")


def check_recording_dies_immediately() -> None:
    class _DeadPopen(_FakePopen):
        def __init__(self, args, **kwargs):
            super().__init__(args, **kwargs)
            self._path.write_bytes(b"partial")
            self.returncode = 1

    _FakePopen.instances.clear()
    original = _patch_recording(_DeadPopen)
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "dead.mp4"
        try:
            assert capture.start_recording(target) is None
            assert capture.recording() is False
            assert not target.exists(), "dead ffmpeg left a corrupt file"
        finally:
            _restore_recording(original)
    print("recording immediate death ok")


def check_recording_stubborn() -> None:
    _FakePopen.instances.clear()
    original = _patch_recording(_StubbornPopen)
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "stubborn.mp4"
        try:
            assert capture.start_recording(target) == target
            process = _FakePopen.instances[-1]
            assert capture.stop_recording() is None
            assert process.terminated is True
            assert process.stdin.data == b"q"
            assert not target.exists(), "killed recording was not deleted"
        finally:
            _restore_recording(original)
    print("recording terminate ok")


def check_recording_failures() -> None:
    class _BrokenPopen:
        def __init__(self, *args, **kwargs):
            raise OSError("no ffmpeg")

    original = _patch_recording(_BrokenPopen)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            assert capture.start_recording(Path(tmp) / "x.mp4") is None
            assert capture.recording() is False
        finally:
            _restore_recording(original)

    original = _patch_recording(_FakePopen)
    try:
        capture.platform.IS_WINDOWS = False
        with tempfile.TemporaryDirectory() as tmp:
            assert capture.start_recording(Path(tmp) / "x.mp4") is None
    finally:
        _restore_recording(original)

    original = _patch_recording(_FakePopen)
    try:
        capture.ffmpeg_available = lambda: False
        with tempfile.TemporaryDirectory() as tmp:
            assert capture.start_recording(Path(tmp) / "x.mp4") is None
    finally:
        _restore_recording(original)
    print("recording failures ok")


def main() -> int:
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    check_ffmpeg_detection()
    check_screenshot()
    check_ocr()
    check_ocr_limits()
    check_job_object()
    check_recording_command()
    check_recording_start_stop()
    check_recording_paths()
    check_recording_exit_states()
    check_recording_dies_immediately()
    check_recording_stubborn()
    check_recording_failures()
    print("capture check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
