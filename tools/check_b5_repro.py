"""B5 bug-tester repro: screenshot/OCR, recording, LAN transfer and hotkey.

Every check asserts the fixed behaviour, so this file fails on the current B5
code and passes once the reported defects are fixed.  Offscreen only: OCR,
ffmpeg and hotkey registration are mocked; the LAN server binds 127.0.0.1 with
a handful of sockets; no %APPDATA% write and no external network.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox  # noqa: E402

from dynamic_island import capture, config, i18n, platform, transfer  # noqa: E402
from dynamic_island.ui import command, settings  # noqa: E402
from dynamic_island.ui.actions import CaptureActions  # noqa: E402
from dynamic_island.ui.transfer import TransferDialog  # noqa: E402

_TMP = Path(tempfile.mkdtemp(prefix="b5_repro_"))


# --------------------------------------------------------------------- helpers
def _wait(condition, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        QTest.qWait(10)
    return bool(condition())


def _flush() -> None:
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()


def _patch_capture(**values) -> dict:
    saved = {name: getattr(capture, name) for name in values}
    for name, value in values.items():
        setattr(capture, name, value)
    return saved


def _restore_capture(saved: dict) -> None:
    for name, value in saved.items():
        setattr(capture, name, value)


class FakeIsland:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or {}
        self.visible = True
        self.notifications: list[dict] = []
        self.hides = 0
        self.reveals = 0
        self.suppress = False

    def isVisible(self) -> bool:
        return self.visible

    def hide(self) -> None:
        self.hides += 1
        self.visible = False

    def reveal(self) -> None:
        self.reveals += 1
        self.visible = True

    def show_notification(self, payload: dict) -> bool:
        self.notifications.append(dict(payload))
        return not self.suppress


class FakeTray:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def showMessage(self, title, body, *args) -> None:
        self.messages.append((str(title), str(body)))


# ------------------------------------------------------- 1. ffmpeg job object
def check_ffmpeg_killed_with_app() -> None:
    """ffmpeg must die with the app: a kill-on-close Job Object, not cleanup-only."""
    if not platform.IS_WINDOWS:
        print("  (not Windows: job object check skipped)")
        return
    attach = getattr(capture, "_job_attach", None)
    close = getattr(capture, "_job_close", None)
    assert callable(attach), (
        "capture has no _job_attach(process): ffmpeg survives an app crash/kill")
    assert callable(close), "capture has no _job_close() for the Job Object"

    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        assert attach(child) is True, "_job_attach failed for a real child process"
        assert child.poll() is None, "child died before the job was closed"
        close()
        child.wait(timeout=5)
        assert child.returncode is not None, (
            "closing the Job Object did not terminate the child")
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)

    # start_recording must attach the actual ffmpeg process to that job.
    class _AlivePopen:
        def __init__(self, args, **kwargs):
            self.args = list(args)
            self.kwargs = kwargs
            self.stdin = _Stdin()
            self.returncode = None
            self._path = Path(args[-1])
            self._handle = 4242

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            self.returncode = 0
            self._path.write_bytes(b"\x00\x00\x00\x18ftypmp42")
            return 0

        def terminate(self):
            self.returncode = 1

        def kill(self):
            self.returncode = 1

    attached: list[object] = []
    saved_attach = capture._job_attach
    capture._job_attach = lambda process: attached.append(process) or True
    try:
        original = _patch_recording(_AlivePopen)
        with tempfile.TemporaryDirectory() as tmp:
            try:
                target = Path(tmp) / "job.mp4"
                assert capture.start_recording(target) == target
                assert attached and attached[0] is capture._process, (
                    "start_recording did not attach ffmpeg to the job")
                capture.stop_recording()
            finally:
                _restore_recording(original)
    finally:
        capture._job_attach = saved_attach


# ------------------------------------------------- 2. unauthenticated LAN flood
def check_transfer_connection_flood() -> None:
    """ThreadingHTTPServer must not spawn an unbounded thread per idle socket."""
    with tempfile.TemporaryDirectory() as tmp:
        server = transfer.TransferServer(
            shelf_dir=tmp, ttl=30.0, bind_host="127.0.0.1")
        assert server.start(), "transfer server failed to start"
        sockets: list[socket.socket] = []
        try:
            baseline = threading.active_count()
            for _ in range(24):
                sockets.append(socket.create_connection(
                    ("127.0.0.1", server.port), timeout=2))
                time.sleep(0.005)
            deadline = time.monotonic() + 1.0
            delta = 0
            while time.monotonic() < deadline:
                delta = threading.active_count() - baseline
                if delta >= 24:
                    break
                time.sleep(0.02)
            assert delta <= 16, (
                f"{delta} idle unauthenticated connections created {delta} "
                "handler threads; add a connection cap / short socket timeout")
        finally:
            for item in sockets:
                try:
                    item.close()
                except OSError:
                    pass
            time.sleep(0.2)
            server.stop()


# ---------------------------------------------- 3. OCR clipboard consent/order
def check_ocr_no_silent_clipboard() -> None:
    """OCR must not silently replace the clipboard without user consent."""
    island = FakeIsland()
    first = Path("shot-1.png")
    gate = threading.Event()
    started = threading.Event()

    def fake_ocr(path):
        started.set()
        gate.wait(3)
        return "FIRST-OCR"

    saved = _patch_capture(
        screenshot=lambda: first, ocr_available=lambda: True, ocr_image=fake_ocr)
    actions = CaptureActions(None, island, delay_ms=0)
    try:
        actions.screenshot()
        assert _wait(started.is_set, 2.0), "OCR did not start"
        QGuiApplication.clipboard().setText("SECRET")
        gate.set()
        assert _wait(
            lambda: actions._ocr_thread is not None
            and not actions._ocr_thread.is_alive(), 1.0), "OCR did not finish"
        QApplication.processEvents()
        assert QGuiApplication.clipboard().text() == "SECRET", (
            "OCR overwrote the clipboard without user consent")
    finally:
        gate.set()
        actions.shutdown()
        _restore_capture(saved)


def check_ocr_generation_order() -> None:
    """With explicit opt-in, a stale OCR result must never win."""
    island = FakeIsland()
    first, second = Path("shot-1.png"), Path("shot-2.png")
    gate = threading.Event()
    started = threading.Event()
    shot = {"n": 0}

    def fake_shot():
        shot["n"] += 1
        return first if shot["n"] == 1 else second

    def ordered_ocr(path):
        if path == first:
            started.set()
            gate.wait(3)
            return "FIRST-OCR"
        return "SECOND-OCR"

    try:
        actions = CaptureActions(None, island, delay_ms=0, copy_ocr=True)
    except TypeError as exc:
        raise AssertionError(
            "CaptureActions has no copy_ocr opt-in; refusing to run is not "
            "enough if users cannot enable it") from exc
    saved = _patch_capture(
        screenshot=fake_shot, ocr_available=lambda: True, ocr_image=ordered_ocr)
    try:
        QGuiApplication.clipboard().setText("KEEP")
        actions.screenshot()
        assert _wait(started.is_set, 2.0), "first OCR did not start"
        first_thread = actions._ocr_thread
        assert first_thread is not None
        actions.screenshot()
        assert _wait(lambda: QGuiApplication.clipboard().text() == "SECOND-OCR",
                     2.0), "latest OCR text was not copied"
        gate.set()
        assert _wait(lambda: not first_thread.is_alive(), 1.0), (
            "first OCR did not finish")
        QApplication.processEvents()
        assert QGuiApplication.clipboard().text() == "SECOND-OCR", (
            "stale OCR completed after the newest one and overwrote it")
    finally:
        gate.set()
        actions.shutdown()
        _restore_capture(saved)


# ------------------------------------------- 4. stop_recording file outcomes
class _Stdin:
    def __init__(self, broken: bool = False) -> None:
        self.data = b""
        self.broken = broken

    def write(self, data: bytes) -> None:
        if self.broken:
            raise OSError("pipe closed")
        self.data += data

    def flush(self) -> None:
        pass


class _FakePopen:
    def __init__(self, args, **kwargs):
        self.args = list(args)
        self.kwargs = kwargs
        self.stdin = _Stdin()
        self.returncode = None
        self.terminated = False
        self.killed = False
        self._path = Path(args[-1])

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = 0
        self._path.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        return 0

    def terminate(self):
        self.terminated = True
        self.returncode = 1

    def kill(self):
        self.killed = True
        self.returncode = 1


class _NonZeroPopen(_FakePopen):
    def wait(self, timeout=None):
        self.returncode = 1
        self._path.write_bytes(b"partial-corrupt")
        return 1


class _FakeSubprocess:
    PIPE = subprocess.PIPE
    DEVNULL = subprocess.DEVNULL
    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self, popen):
        self.Popen = popen


def _patch_recording(popen) -> tuple:
    original = (capture.subprocess, capture.ffmpeg_available, capture._ffmpeg_path,
                capture.platform.IS_WINDOWS, capture._STARTUP_GRACE_S)
    capture.subprocess = _FakeSubprocess(popen)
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


def check_stop_recording_clean_exit() -> None:
    """A complete file after a crash must survive, and normal stop must work."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "clean.mp4"
        original = _patch_recording(_FakePopen)
        try:
            assert capture.start_recording(target) == target
            process = capture._process
            process.stdin.broken = True         # ffmpeg already exited, pipe closed
            process.returncode = 0
            target.write_bytes(b"\x00\x00\x00\x18ftypmp42-complete")
            stopped = capture.stop_recording()
            assert stopped == target, (
                "stop_recording discarded a complete file when ffmpeg had "
                "already exited 0")
            assert target.stat().st_size > 0
        finally:
            _restore_recording(original)

    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "normal.mp4"
        original = _patch_recording(_FakePopen)
        try:
            assert capture.start_recording(target) == target
            assert capture.stop_recording() == target
            assert target.stat().st_size > 0
        finally:
            _restore_recording(original)


def check_stop_recording_nonzero() -> None:
    """A non-zero ffmpeg exit after 'q' must not be reported as success."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "bad.mp4"
        original = _patch_recording(_NonZeroPopen)
        try:
            assert capture.start_recording(target) == target
            stopped = capture.stop_recording()
            assert stopped is None, (
                "stop_recording reported success for a non-zero ffmpeg exit")
            assert not target.exists(), "corrupt partial file was left behind"
        finally:
            _restore_recording(original)


def check_recording_preexisting_target() -> None:
    """Recording must never overwrite a file that existed before it started."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "existing.mp4"
        target.write_bytes(b"USER-DATA")
        original = _patch_recording(_FakePopen)
        try:
            started = capture.start_recording(target)
            if started == target:
                capture.stop_recording()
            assert target.read_bytes() == b"USER-DATA", (
                "recording overwrote/deleted a pre-existing target file")
        finally:
            _restore_recording(original)


def check_recording_command_guards() -> None:
    args = capture._recording_command("ffmpeg", Path("out.mp4"), 30)
    assert "-fs" in args, "recording command has no output size cap (-fs)"
    limit = args[args.index("-fs") + 1]
    assert limit and (limit.isdigit() or limit[-1:].upper() in ("B", "K", "M", "G", "T")), (
        f"bad -fs limit: {limit!r}")


# ------------------------------------------------ 5. phone host picker + modal
class FakeServer:
    def __init__(self, port: int) -> None:
        self.port = port
        self.host = "192.168.1.10"
        self.left = 300.0
        self.on_upload = None
        self.starts = 0
        self.stops = 0
        self.qr_calls = 0

    def _url(self) -> str:
        return f"http://{self.host}:{self.port}/tok/"

    def start(self) -> bool:
        self.starts += 1
        return True

    def stop(self) -> None:
        self.stops += 1

    def url(self) -> str:
        return self._url()

    def addresses(self) -> list[str]:
        return ["192.168.1.10", "10.0.0.5"]

    def set_host(self, host: str) -> None:
        self.host = str(host)

    def qr_png(self, url=None) -> bytes:
        self.qr_calls += 1
        return b""

    def files(self) -> list[dict]:
        return []

    def remaining(self) -> float:
        return self.left


class FakeFactory:
    def __init__(self) -> None:
        self.servers: list[FakeServer] = []

    def __call__(self) -> FakeServer:
        server = FakeServer(9000 + len(self.servers))
        self.servers.append(server)
        return server


def check_phone_host_picker() -> None:
    """The LAN address must be selectable and regenerate the link/QR."""
    factory = FakeFactory()
    dialog = TransferDialog(None, server_factory=factory)
    try:
        dialog.show()
        QApplication.processEvents()
        server = factory.servers[0]
        combo = getattr(dialog, "host_combo", None) or dialog.findChild(QComboBox)
        assert combo is not None, (
            "phone dialog has no host picker; the advertised address is read-only")
        assert combo.count() >= 2, (
            f"host picker lists {combo.count()} addresses, expected at least 2")
        choices = [str(combo.itemData(i) or combo.itemText(i))
                   for i in range(combo.count())]
        assert any("192.168.1.10" in choice for choice in choices), choices
        assert any("10.0.0.5" in choice for choice in choices), choices
        assert dialog.url_edit.text() == server.url()

        before = server.qr_calls
        combo.setCurrentIndex(next(i for i, choice in enumerate(choices)
                                   if "10.0.0.5" in choice))
        QApplication.processEvents()
        assert server.host == "10.0.0.5", (
            "changing the host did not update the advertised address")
        assert dialog.url_edit.text() == server.url(), (
            "link was not regenerated for the selected host")
        assert server.qr_calls > before, "QR was not regenerated for the new host"
    finally:
        dialog.close()
        _flush()

    with tempfile.TemporaryDirectory() as tmp:
        real = transfer.TransferServer(
            shelf_dir=tmp, ttl=30.0, bind_host="127.0.0.1")
        assert callable(getattr(real, "addresses", None)), (
            "TransferServer has no addresses() for the host picker")
        assert callable(getattr(real, "set_host", None)), (
            "TransferServer has no set_host() to regenerate the link")
        assert real.start()
        try:
            addresses = real.addresses()
            assert isinstance(addresses, list), addresses
            assert all(isinstance(item, str) for item in addresses), addresses
            real.set_host("10.9.8.7")
            assert real.url().startswith("http://10.9.8.7:"), real.url()
        finally:
            real.stop()


def check_phone_dialog_modality() -> None:
    """The 10-minute phone session must not block every app window."""
    factory = FakeFactory()
    dialog = TransferDialog(None, server_factory=factory)
    try:
        dialog.show()
        QApplication.processEvents()
        assert dialog.windowModality() != Qt.WindowModality.ApplicationModal, (
            "phone dialog is application-modal; it blocks the whole app for 10 min")
    finally:
        dialog.close()
        _flush()

    with tempfile.TemporaryDirectory() as tmp:
        real = transfer.TransferServer(
            shelf_dir=tmp, ttl=30.0, bind_host="127.0.0.1")
        assert callable(getattr(real, "addresses", None)), (
            "TransferServer has no addresses() for the host picker")
        assert callable(getattr(real, "set_host", None)), (
            "TransferServer has no set_host() to regenerate the link")
        assert real.start()
        try:
            addresses = real.addresses()
            assert isinstance(addresses, list), addresses
            assert all(isinstance(item, str) for item in addresses), addresses
            real.set_host("10.9.8.7")
            assert real.url().startswith("http://10.9.8.7:"), real.url()
        finally:
            real.stop()


# ------------------------------------------------------ 6. hotkey probe/rollback
def check_hotkey_probe_and_rollback() -> None:
    probe = getattr(command, "probe_hotkey", None)
    assert callable(probe), (
        "command has no probe_hotkey(); settings validates syntax only")

    original = (command.platform.IS_WINDOWS, command._register_hotkey,
                command._unregister_hotkey)
    command.platform.IS_WINDOWS = True
    try:
        calls: list[tuple] = []
        unregistered: list[int] = []
        command._register_hotkey = lambda hid, mods, vk: calls.append(
            (hid, mods, vk)) or True
        command._unregister_hotkey = unregistered.append
        assert probe("ctrl+alt+space") is True
        assert calls and unregistered == [calls[-1][0]], (
            "successful probe did not unregister its temporary hotkey")

        calls.clear()
        unregistered.clear()
        command._register_hotkey = lambda hid, mods, vk: False
        assert probe("ctrl+alt+space") is False, (
            "probe reported a taken hotkey as available")

        # Atomic reconfigure: keep the old registration when the new one is taken.
        old, new = "ctrl+alt+space", "ctrl+shift+f9"
        old_pair, new_pair = command.parse_hotkey(old), command.parse_hotkey(new)
        allowed = {old_pair}
        command._register_hotkey = lambda hid, mods, vk: (mods, vk) in allowed
        command._unregister_hotkey = lambda hid: None
        hotkey = command.GlobalHotkey({"command_hotkey": old})
        reconfigure = getattr(hotkey, "reconfigure", None)
        assert callable(reconfigure), (
            "GlobalHotkey has no reconfigure(); a failed apply leaves no hotkey")
        try:
            assert hotkey.start() is True
            assert reconfigure({"command_hotkey": new}) is False
            assert hotkey.started is True and hotkey.hotkey == old, (
                "failed reconfigure removed the working hotkey")
            allowed.add(new_pair)
            assert reconfigure({"command_hotkey": new}) is True
            assert hotkey.started is True and hotkey.hotkey == new
        finally:
            hotkey.stop()
    finally:
        (command.platform.IS_WINDOWS, command._register_hotkey,
         command._unregister_hotkey) = original


def check_settings_reject_taken_hotkey() -> None:
    """Settings must probe the OS and refuse to save an already-taken key."""
    real_enabled = settings.autostart.is_enabled
    real_save = settings.config.save_config
    real_warning = settings.QMessageBox.warning
    original = (command.platform.IS_WINDOWS, command._register_hotkey,
                command._unregister_hotkey)
    writes: list[dict] = []
    warnings: list[str] = []
    settings.autostart.is_enabled = lambda: False
    settings.config.save_config = lambda data: writes.append(data)
    settings.QMessageBox.warning = staticmethod(
        lambda *args, **kwargs: warnings.append(str(args[2] if len(args) > 2 else args)))
    command.platform.IS_WINDOWS = True
    command._register_hotkey = lambda hid, mods, vk: False
    command._unregister_hotkey = lambda hid: None
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    cfg["command_hotkey"] = "ctrl+alt+space"
    dialog = None
    try:
        dialog = settings.SettingsDialog(cfg)
        dialog.command_hotkey_edit.setText("ctrl+shift+f9")
        saved: list[dict] = []
        dialog.saved.connect(saved.append)
        dialog.save()
        assert saved == [] and writes == [], (
            "settings saved a hotkey that RegisterHotKey cannot bind")
        assert warnings, "settings saved a taken hotkey without any warning"
        assert cfg["command_hotkey"] == "ctrl+alt+space", (
            "settings mutated the config before the registration check")
    finally:
        if dialog is not None:
            dialog.close()
        settings.autostart.is_enabled = real_enabled
        settings.config.save_config = real_save
        settings.QMessageBox.warning = real_warning
        (command.platform.IS_WINDOWS, command._register_hotkey,
         command._unregister_hotkey) = original


# ---------------------------------------- 7. recording watcher (ffmpeg died)
def check_recording_watcher() -> None:
    island = FakeIsland()
    state = {"active": False}
    stop_calls: list[int] = []

    def start_recording(fps=30):
        state["active"] = True
        return Path("recording.mp4")

    def stop_recording():
        stop_calls.append(1)
        state["active"] = False
        return None

    saved = _patch_capture(
        recording=lambda: state["active"], start_recording=start_recording,
        stop_recording=stop_recording)
    actions = CaptureActions(None, island, delay_ms=0)
    events: list[bool] = []
    actions.recording_changed.connect(events.append)
    try:
        actions.toggle_recording()
        assert events == [True], events
        state["active"] = False  # ffmpeg died on its own
        assert _wait(lambda: events == [True, False], 2.5), (
            "recording died but the tray still shows 'Ferma registrazione'")
        assert stop_calls, "dead recording was not cleaned up"
        assert island.notifications[-1]["kind"] == "error", island.notifications[-1]
    finally:
        actions.shutdown()
        _restore_capture(saved)


# ------------------------------------ 8. screenshot exception + tray fallback
def check_screenshot_raise_restores_island() -> None:
    island = FakeIsland()
    saved = _patch_capture(
        screenshot=lambda: (_ for _ in ()).throw(RuntimeError("grab failed")))
    actions = CaptureActions(None, island, delay_ms=0)
    try:
        island.visible = False           # hidden by screenshot()
        actions._was_visible = True
        actions._shot_pending = True
        try:
            actions._capture_screen()
        except RuntimeError:
            pass
        assert island.reveals == 1 and island.isVisible(), (
            "screenshot() raising left the island hidden forever")
        assert island.notifications and \
            island.notifications[-1]["title"] == i18n.t("Screenshot non riuscito")
    finally:
        actions.shutdown()
        _restore_capture(saved)


def check_notification_tray_fallback() -> None:
    island = FakeIsland()
    island.suppress = True               # user-hidden/focus: island drops it
    tray = FakeTray()
    try:
        actions = CaptureActions(None, island, delay_ms=0, tray=tray)
    except TypeError as exc:
        raise AssertionError(
            "CaptureActions has no tray fallback for dropped notifications") from exc
    saved = _patch_capture(screenshot=lambda: None)
    try:
        actions._was_visible = False
        actions._capture_screen()
        assert tray.messages, (
            "notification dropped by the island and never sent to the tray")
    finally:
        actions.shutdown()
        _restore_capture(saved)


# --------------------------------------------------------------- 9. fps inf
def check_recording_fps_overflow() -> None:
    island = FakeIsland({"record_fps": float("inf")})
    called: list[int] = []
    saved = _patch_capture(
        recording=lambda: False,
        start_recording=lambda fps=30: called.append(fps) or Path("rec.mp4"),
        stop_recording=lambda: None)
    actions = CaptureActions(None, island, delay_ms=0)
    try:
        actions.toggle_recording()
        assert called == [30], (
            f"record_fps=inf produced {called} instead of the 30 fps fallback")
    except OverflowError as exc:
        raise AssertionError(
            "record_fps=inf raises OverflowError on the GUI thread") from exc
    finally:
        actions.shutdown()
        _restore_capture(saved)


# -------------------------------------- 10. transfer limits and in-flight TTL
def _status_of(raw: bytes) -> int:
    assert raw.startswith(b"HTTP/1."), raw[:80]
    return int(raw.split(b" ", 2)[1])


def check_transfer_content_length() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        server = transfer.TransferServer(
            shelf_dir=tmp, ttl=30.0, bind_host="127.0.0.1")
        assert server.start()
        try:
            sock = socket.create_connection(("127.0.0.1", server.port), timeout=3)
            try:
                sock.sendall((
                    f"PUT /{server.token}/upload/huge.bin HTTP/1.1\r\n"
                    f"Host: 127.0.0.1\r\nContent-Length: {'9' * 5000}\r\n\r\n"
                ).encode("ascii"))
                sock.settimeout(2)
                raw = sock.recv(65536)
            finally:
                sock.close()
            assert raw, "5,000-digit Content-Length crashed the handler"
            assert _status_of(raw) in (400, 411, 413), raw[:120]
        finally:
            server.stop()


def check_transfer_ttl_closes_in_flight() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        server = transfer.TransferServer(
            shelf_dir=tmp, ttl=1.0, bind_host="127.0.0.1")
        assert server.start()
        sock = socket.create_connection(("127.0.0.1", server.port), timeout=10)
        try:
            sock.sendall((
                f"PUT /{server.token}/upload/slow.bin HTTP/1.1\r\n"
                f"Host: 127.0.0.1\r\nContent-Length: 100\r\n\r\nabc"
            ).encode("ascii"))
            deadline = time.monotonic() + 6.0
            while server.running and time.monotonic() < deadline:
                time.sleep(0.02)
            assert not server.running, "TTL watchdog did not stop the server"
            sock.settimeout(2.0)
            try:
                data = sock.recv(65536)
            except TimeoutError as exc:
                raise AssertionError(
                    "expired session left an in-flight upload socket open") from exc
            except ConnectionResetError:
                data = b""
            assert data == b"" or _status_of(data) == 503, (
                f"unexpected response after expiry: {data[:80]!r}")
        finally:
            sock.close()
            server.stop()


# ---------------------------------------------------------- 11. page language
def check_transfer_page_language() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        server = transfer.TransferServer(
            shelf_dir=tmp, ttl=30.0, bind_host="127.0.0.1")
        assert server.start()
        i18n.set_language("en")
        try:
            page = server.page_html()
            assert "Scegli un file" not in page and "Scade tra" not in page, (
                "LAN page is hard-coded Italian while the UI language is English")
            assert "Choose a file" in page or "Expires in" in page, \
                "LAN page has no English strings"
        finally:
            i18n.set_language("it")
            server.stop()


def check_transfer_page_filename_placeholders() -> None:
    """A file name must render literally, not collide with page placeholders."""
    with tempfile.TemporaryDirectory() as tmp:
        shelf = Path(tmp)
        name = "a{{LEFT}}b.txt"
        (shelf / name).write_bytes(b"x")
        server = transfer.TransferServer(
            shelf_dir=shelf, ttl=30.0, bind_host="127.0.0.1")
        assert server.start()
        try:
            page = server.page_html()
            assert name in page, (
                "file name was mangled by the page placeholder replacement")
        finally:
            server.stop()


CHECKS = (
    check_ffmpeg_killed_with_app,
    check_transfer_connection_flood,
    check_ocr_no_silent_clipboard,
    check_ocr_generation_order,
    check_stop_recording_clean_exit,
    check_stop_recording_nonzero,
    check_recording_preexisting_target,
    check_recording_command_guards,
    check_phone_host_picker,
    check_phone_dialog_modality,
    check_hotkey_probe_and_rollback,
    check_settings_reject_taken_hotkey,
    check_recording_watcher,
    check_screenshot_raise_restores_island,
    check_notification_tray_fallback,
    check_recording_fps_overflow,
    check_transfer_content_length,
    check_transfer_ttl_closes_in_flight,
    check_transfer_page_language,
    check_transfer_page_filename_placeholders,
)


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841
    i18n.set_language("it")
    failures = 0
    try:
        for check in CHECKS:
            try:
                check()
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"FAIL {check.__name__}: {exc}")
                traceback.print_exc(limit=2)
            else:
                print(f"PASS {check.__name__}")
    finally:
        import shutil
        shutil.rmtree(_TMP, ignore_errors=True)
    if failures:
        print(f"b5 repro: {failures} failure(s)")
        return 1
    print("b5 repro ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
