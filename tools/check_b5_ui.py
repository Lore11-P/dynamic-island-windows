"""Self-check for B5: capture actions, command palette, hotkey, settings, EN."""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dynamic_island import capture, config, i18n  # noqa: E402
from dynamic_island.ui import command, settings  # noqa: E402
from dynamic_island.ui.actions import CaptureActions  # noqa: E402
from dynamic_island.ui.island import Island  # noqa: E402


class FakeIsland:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or {"record_fps": 60}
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
        self.notifications.append(payload)
        return not self.suppress


class FakeTray:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def showMessage(self, title, body, *args) -> None:
        self.messages.append((str(title), str(body)))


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


def check_screenshot_and_ocr() -> None:
    island = FakeIsland()
    seen: dict[str, object] = {}
    target = Path(os.environ.get("TEMP", ".")) / "b5-screenshot.png"

    def fake_screenshot():
        seen["visible"] = island.isVisible()
        return target

    def fake_ocr(path):
        seen["ocr_thread"] = threading.get_ident()
        seen["ocr_path"] = path
        return "HELLO B5"

    saved = _patch_capture(
        screenshot=fake_screenshot, ocr_available=lambda: True, ocr_image=fake_ocr)
    actions = CaptureActions(None, island, delay_ms=0, copy_ocr=True)
    try:
        QApplication.clipboard().clear()
        actions.screenshot()
        assert island.isVisible() is False, "island not hidden before capture"
        assert _wait(lambda: len(island.notifications) >= 1), "no screenshot notice"
        assert seen["visible"] is False, "capture ran with the island visible"
        assert island.reveals == 1 and island.isVisible() is True
        first = island.notifications[0]
        assert first["title"] == i18n.t("Screenshot salvato"), first
        assert str(target) in first["subtitle"]

        assert _wait(lambda: QApplication.clipboard().text() == "HELLO B5"), \
            "OCR text was not copied"
        assert seen["ocr_thread"] != threading.get_ident(), "OCR ran on the GUI thread"
        assert seen["ocr_path"] == target
        assert island.notifications[-1]["title"] == i18n.t("Testo riconosciuto/copiato")

        # A second click while the timer is pending is ignored.
        actions.screenshot()
        actions.screenshot()
        assert actions._shot_pending is True
        _wait(lambda: actions._shot_pending is False)
    finally:
        actions.shutdown()
        _restore_capture(saved)
    print("screenshot/OCR action ok")


def check_ocr_consent_and_generation() -> None:
    island = FakeIsland()
    gate = threading.Event()
    started = threading.Event()
    first = Path("b5-shot-1.png")
    second = Path("b5-shot-2.png")

    def fake_ocr(path):
        if path == first:
            started.set()
            gate.wait(3)
            return "FIRST-OCR"
        return "SECOND-OCR"

    shot = {"n": 0}

    def fake_shot():
        shot["n"] += 1
        return first if shot["n"] == 1 else second

    saved = _patch_capture(
        screenshot=fake_shot, ocr_available=lambda: True, ocr_image=fake_ocr)
    actions = CaptureActions(None, island, delay_ms=0)
    try:
        QApplication.clipboard().setText("KEEP")
        actions.screenshot()
        assert _wait(started.is_set, 2), "default OCR did not run"
        gate.set()
        assert _wait(lambda: actions._ocr_thread is not None
                     and not actions._ocr_thread.is_alive(), 1.5)
        QApplication.processEvents()
        assert QApplication.clipboard().text() == "KEEP", \
            "OCR copied without opt-in"
        assert island.notifications[-1]["title"] == i18n.t("Testo riconosciuto")
    finally:
        gate.set()
        actions.shutdown()
        _restore_capture(saved)

    island = FakeIsland()
    gate = threading.Event()
    started = threading.Event()
    shot["n"] = 0
    actions = CaptureActions(None, island, delay_ms=0, copy_ocr=True)
    saved = _patch_capture(
        screenshot=fake_shot, ocr_available=lambda: True, ocr_image=fake_ocr)
    try:
        QApplication.clipboard().setText("OLD")
        actions.screenshot()
        assert _wait(started.is_set, 2), "first OCR did not start"
        first_thread = actions._ocr_thread
        actions.screenshot()
        assert _wait(lambda: QApplication.clipboard().text() == "SECOND-OCR", 2)
        gate.set()
        assert _wait(lambda: not first_thread.is_alive(), 2)
        QApplication.processEvents()
        assert QApplication.clipboard().text() == "SECOND-OCR", \
            "stale OCR overwrote the newest result"
    finally:
        gate.set()
        actions.shutdown()
        _restore_capture(saved)
    print("OCR consent/generation ok")


def check_screenshot_failure_and_ocr_unavailable() -> None:
    island = FakeIsland()
    saved = _patch_capture(
        screenshot=lambda: None, ocr_available=lambda: False, ocr_image=lambda _p: None)
    actions = CaptureActions(None, island, delay_ms=0)
    try:
        actions.screenshot()
        assert _wait(lambda: island.notifications), "no failure notice"
        assert island.notifications[-1]["title"] == i18n.t("Screenshot non riuscito")
        assert island.isVisible() is True, "island not restored after failure"

        island.notifications.clear()
        _restore_capture(saved)
        saved = _patch_capture(
            screenshot=lambda: (_ for _ in ()).throw(RuntimeError("grab failed")),
            ocr_available=lambda: False, ocr_image=lambda _p: None)
        island.visible = False
        actions._was_visible = True
        actions._shot_pending = True
        actions._capture_screen()
        assert island.reveals >= 1 and island.isVisible(), \
            "exception left the island hidden"
        assert island.notifications[-1]["title"] == i18n.t("Screenshot non riuscito")

        # A dropped notification goes to the tray fallback.
        island.suppress = True
        tray = FakeTray()
        tray_actions = CaptureActions(None, island, delay_ms=0, tray=tray)
        try:
            tray_actions._was_visible = False
            tray_actions._capture_screen()
            assert tray.messages, "dropped notification did not reach the tray"
        finally:
            tray_actions.shutdown()
            island.suppress = False

        _restore_capture(saved)
        saved = _patch_capture(
            screenshot=lambda: Path("shot.png"), ocr_available=lambda: False,
            ocr_image=lambda _p: None)
        island.notifications.clear()
        island.visible = True
        actions.screenshot()
        assert _wait(lambda: island.notifications)
        before = len(island.notifications)
        QTest.qWait(80)
        assert len(island.notifications) == before, "OCR-unavailable was noisy"
    finally:
        actions.shutdown()
        _restore_capture(saved)
    print("screenshot failure/OCR quiet ok")


def check_recording_toggle() -> None:
    island = FakeIsland({"record_fps": 60})
    state = {"active": False}
    calls: dict[str, object] = {}

    def start_recording(fps=30):
        calls["fps"] = fps
        state["active"] = True
        return Path("recording.mp4")

    def stop_recording():
        calls["stop_thread"] = threading.get_ident()
        state["active"] = False
        return Path("recording.mp4")

    saved = _patch_capture(
        recording=lambda: state["active"], start_recording=start_recording,
        stop_recording=stop_recording)
    actions = CaptureActions(None, island)
    events: list[bool] = []
    actions.recording_changed.connect(events.append)
    try:
        actions.toggle_recording()
        assert calls["fps"] == 60, calls
        assert events == [True], events
        assert island.notifications[-1]["title"] == i18n.t("Registrazione avviata")
        assert state["active"] is True

        actions.toggle_recording()
        assert _wait(lambda: events == [True, False]), events
        assert calls["stop_thread"] != threading.get_ident(), "stop blocked the GUI"
        assert island.notifications[-1]["title"] == i18n.t("Registrazione terminata")
        assert state["active"] is False

        state["active"] = True
        actions.shutdown()
        assert state["active"] is False, "shutdown did not stop the recorder"
    finally:
        state["active"] = False
        actions.shutdown()
        _restore_capture(saved)
    print("recording toggle/shutdown ok")


def check_recording_watcher_and_fps() -> None:
    island = FakeIsland({"record_fps": float("inf")})
    state = {"active": False}
    calls: list[int] = []

    def start_recording(fps=30):
        calls.append(fps)
        state["active"] = True
        return Path("recording.mp4")

    def stop_recording():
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
        assert calls == [30], f"record_fps=inf produced {calls}"
        assert events == [True]
        state["active"] = False  # ffmpeg died on its own
        assert _wait(lambda: events == [True, False], 2.5), \
            "dead recording kept the tray label"
        assert island.notifications[-1]["kind"] == "error"
        assert island.notifications[-1]["title"] == i18n.t("Registrazione interrotta")
    finally:
        actions.shutdown()
        _restore_capture(saved)
    print("recording watcher/fps ok")


def check_recording_failures() -> None:
    island = FakeIsland()
    saved = _patch_capture(
        recording=lambda: False, start_recording=lambda fps=30: None,
        stop_recording=lambda: None)
    actions = CaptureActions(None, island)
    events: list[bool] = []
    actions.recording_changed.connect(events.append)
    try:
        actions.toggle_recording()
        assert events == [False]
        assert island.notifications[-1]["title"] == i18n.t("Registrazione non disponibile")

        _restore_capture(saved)
        saved = _patch_capture(
            recording=lambda: True, start_recording=lambda fps=30: None,
            stop_recording=lambda: None)
        events.clear()
        actions.toggle_recording()
        assert _wait(lambda: events == [False]), events
        assert island.notifications[-1]["title"] == i18n.t("Registrazione non salvata")
    finally:
        actions.shutdown()
        _restore_capture(saved)
    print("recording failures ok")


def check_command_list() -> None:
    order = ["settings", "map", "clipboard", "timers", "notifications",
             "approvals", "screenshot", "record", "phone"]
    runs: list[str] = []
    descriptors = command.default_commands({key: (lambda k=key: runs.append(k))
                                            for key in order})
    assert [item["id"] for item in descriptors] == order, descriptors
    assert all(item["title"] and item["hint"] for item in descriptors)
    for item in descriptors:
        item["run"]()
    assert runs == order, runs

    i18n.set_language("en")
    assert command.default_commands({"record": lambda: None})[0]["title"] == "Record screen"
    i18n.set_language("it")

    filt = command.CommandBar(descriptors)
    try:
        filt.filter("telefono")
        assert [item["id"] for item in filt._visible] == ["phone"], filt._visible
    finally:
        filt.close()
        _flush()
    print("command list ok")


def check_hotkey_lifecycle() -> None:
    original = (command.platform.IS_WINDOWS, command._register_hotkey,
                command._unregister_hotkey)
    registered: list[int] = []
    unregistered: list[int] = []
    command.platform.IS_WINDOWS = True
    command._register_hotkey = lambda hotkey_id, mods, vk: (
        registered.append(hotkey_id) or True)
    command._unregister_hotkey = unregistered.append
    hotkey = command.GlobalHotkey({"command_hotkey": "ctrl+alt+space"})
    seen: list[str] = []
    hotkey.activated.connect(lambda: seen.append("hit"))
    try:
        assert registered == [], "hotkey registered on construction"
        assert hotkey.start() is True and hotkey.started is True
        hotkey.stop()
        assert hotkey.started is False and unregistered == registered
        assert hotkey.start() is True
    finally:
        hotkey.stop()
        command.platform.IS_WINDOWS, command._register_hotkey, \
            command._unregister_hotkey = original
    assert registered and unregistered == registered, (registered, unregistered)
    print("hotkey start/stop mocked ok")


def check_settings_validation() -> None:
    real_enabled = settings.autostart.is_enabled
    real_save = settings.config.save_config
    real_warning = settings.QMessageBox.warning
    real_probe = settings.probe_hotkey
    writes: list[dict] = []
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    settings.autostart.is_enabled = lambda: False
    settings.config.save_config = lambda data: writes.append(data)
    probed: list[str] = []
    settings.probe_hotkey = lambda text: probed.append(text) or True
    settings.QMessageBox.warning = staticmethod(
        lambda *args, **kwargs: settings.QMessageBox.StandardButton.Ok)

    active_cfg = dict(config.DEFAULT_CONFIG)
    active_cfg["autostart"] = False
    unchanged = settings.SettingsDialog(active_cfg)
    try:
        unchanged.save()
        assert probed == [], "settings probed the already-active hotkey"
    finally:
        unchanged.close()
        _flush()
        writes.clear()
        probed.clear()

    dialog = settings.SettingsDialog(cfg)
    try:
        assert dialog.command_hotkey_edit.isEnabled()
        assert dialog.record_fps_combo.isEnabled()
        assert dialog.record_fps_combo.count() == 3
        assert not dialog.ocr_copy_check.isChecked(), "OCR copy must default off"
        assert not settings.PENDING_KEYS

        dialog.command_hotkey_edit.setText("ctrl+alt+nope")
        assert not dialog.hotkey_error.isHidden(), "invalid hotkey not flagged"
        assert "non valida" in dialog.hotkey_error.text()
        saved: list[dict] = []
        dialog.saved.connect(saved.append)
        dialog.save()
        assert saved == [] and writes == [], "invalid hotkey was saved"
        assert dialog.command_hotkey_edit.text() == "ctrl+alt+nope"

        dialog.command_hotkey_edit.setText("ctrl+shift+f9")
        assert dialog.hotkey_error.isHidden(), "valid hotkey still flagged"
        dialog.record_fps_combo.setCurrentIndex(dialog.record_fps_combo.findData(60))
        dialog.ocr_copy_check.setChecked(True)
        dialog.save()
        assert saved and cfg["command_hotkey"] == "ctrl+shift+f9"
        assert cfg["record_fps"] == 60
        assert cfg["ocr_copy"] is True
        assert writes and writes[0] is cfg
        assert "solo video" in " ".join(
            label.text() for label in dialog.findChildren(settings.QLabel))

        inf_cfg = dict(config.DEFAULT_CONFIG)
        inf_cfg["autostart"] = False
        inf_cfg["record_fps"] = float("inf")
        inf_dialog = settings.SettingsDialog(inf_cfg)
        try:
            assert inf_dialog.record_fps_combo.currentData() == 30, \
                "record_fps=inf did not fall back to 30"
        finally:
            inf_dialog.close()
    finally:
        dialog.close()
        _flush()
        settings.autostart.is_enabled = real_enabled
        settings.config.save_config = real_save
        settings.QMessageBox.warning = real_warning
        settings.probe_hotkey = real_probe
        i18n.set_language("it")
    print("settings validation ok")


def check_english_and_wiring() -> None:
    keys = (
        "Telefono", "Telefono\u2026",
        "Invia file all'isola o scarica quelli presenti.",
        "QR non disponibile: usa il link.", "Copia link", "Link copiato",
        "Riavvia", "Aggiorna", "Scade tra", "Sessione scaduta",
        "File ricevuto:", "File sull'isola", "Nessun file sull'isola.",
        "Scaricabile dalla pagina del telefono",
        "Impossibile avviare il server di trasferimento.",
        "Stessa Wi-Fi \u00b7 link valido 10 minuti \u00b7 server attivo solo con "
        "questa finestra aperta",
        "Comandi", "Comandi\u2026", "Digita un comando\u2026",
        "Screenshot salvato", "Screenshot non riuscito",
        "Testo riconosciuto/copiato", "Registra schermo",
        "Ferma registrazione", "Registrazione avviata",
        "Registrazione terminata", "Registrazione non disponibile",
        "Registrazione non salvata", "Nessun file registrato.",
        "Scorciatoia non valida (es. ctrl+alt+space).",
        "Scorciatoia globale non disponibile: {hotkey}",
        "Scorciatoia gi\u00e0 in uso da un altro programma.",
        "Copia testo OCR", "Testo riconosciuto", "Registrazione interrotta",
        "ffmpeg si \u00e8 chiuso prima del previsto.",
        "Indirizzo di rete", "Trasferimento", "Scegli un file",
        "oppure trascinalo qui", "Invio", "Errore:", "troppo grande",
        "rete", "scaduta",
        "chiudi la finestra sull'isola per interrompere.",
        "Solo nella stessa rete Wi-Fi. La pagina scade da sola.",
        "La connessione non \u00e8 cifrata (HTTP): usala solo sulla tua rete.",
        "La registrazione \u00e8 solo video; l'OCR \u00e8 opzionale. Il "
        "collegamento telefono usa la LAN via HTTP.",
    )
    i18n.set_language("en")
    try:
        for key in keys:
            assert key in i18n.EN, f"missing EN key: {key!r}"
            assert i18n.t(key) != key, f"untranslated: {key!r}"
        assert i18n.t("Crociera") == "Crociera"
    finally:
        i18n.set_language("it")

    assert "Screenshot" in i18n.EN
    app_src = (ROOT / "dynamic_island" / "app.py").read_text(encoding="utf-8")
    island_src = (ROOT / "dynamic_island" / "ui" / "island.py").read_text(
        encoding="utf-8")
    for needle in ('t("Screenshot")', 't("Telefono\\u2026")',
                   't("Comandi\\u2026")', 't("Registra schermo")',
                   't("Ferma registrazione")'):
        assert needle in app_src, f"tray wiring missing {needle}"
    for needle in ('t("Screenshot")', 't("Telefono\\u2026")',
                   't("Comandi\\u2026")'):
        assert needle in island_src, f"context menu missing {needle}"
    assert all(hasattr(Island, name) for name in (
        "screenshot_requested", "record_requested", "phone_requested",
        "commands_requested"))
    print("EN keys/wiring ok")


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841
    check_screenshot_and_ocr()
    check_ocr_consent_and_generation()
    check_screenshot_failure_and_ocr_unavailable()
    check_recording_toggle()
    check_recording_watcher_and_fps()
    check_recording_failures()
    check_command_list()
    check_hotkey_lifecycle()
    check_settings_validation()
    check_english_and_wiring()
    print("b5 ui check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
