"""User actions for screenshots, OCR and screen recording.

Capture and OCR stay off the GUI thread. The island is hidden for a moment
before a screenshot so the palette/island itself is never in the picture.
"""
from __future__ import annotations

import math
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from .. import capture
from ..i18n import t


class CaptureActions(QObject):
    """Screenshot/OCR/recording glue between the tray, the island and capture."""

    recording_changed = Signal(bool)
    _ocr_text = Signal(int, object, str)
    _record_finished = Signal(object)

    def __init__(self, hub, island, parent: QObject | None = None,
                 delay_ms: int = 180, copy_ocr: bool = False, tray=None):
        super().__init__(parent)
        self.hub = hub
        self.island = island
        self.copy_ocr = bool(copy_ocr)
        self.tray = tray
        self._delay_ms = max(0, int(delay_ms))
        self._shot_pending = False
        self._was_visible = False
        self._ocr_generation = 0
        self._ocr_thread: threading.Thread | None = None
        self._stop_thread: threading.Thread | None = None
        self._stopping = False

        self._shot_timer = QTimer(self)
        self._shot_timer.setSingleShot(True)
        self._shot_timer.timeout.connect(self._capture_screen)
        self._record_timer = QTimer(self)
        self._record_timer.setInterval(1000)
        self._record_timer.timeout.connect(self._watch_recording)
        self._ocr_text.connect(self._on_ocr_text)
        self._record_finished.connect(self._on_record_finished)

    # ---------------------------------------------------------------- helpers
    def _notify(self, kind: str, title: str, subtitle: str = "") -> None:
        shown = False
        try:
            shown = bool(self.island.show_notification({
                "kind": kind,
                "title": title,
                "subtitle": subtitle,
            }))
        except Exception:
            shown = False
        if shown or self.tray is None:
            return
        try:
            self.tray.showMessage(title, subtitle or title)
        except Exception:
            pass

    # -------------------------------------------------------------- screenshot
    def screenshot(self) -> None:
        if self._shot_pending:
            return
        self._shot_pending = True
        self._was_visible = bool(self.island.isVisible())
        if self._was_visible:
            self.island.hide()
        self._shot_timer.start(self._delay_ms)

    def _capture_screen(self) -> None:
        self._shot_pending = False
        self._ocr_generation += 1
        generation = self._ocr_generation
        was_visible = self._was_visible
        self._was_visible = False
        try:
            path = capture.screenshot()
        except Exception:
            path = None
        finally:
            if was_visible:
                try:
                    self.island.reveal()
                except Exception:
                    pass
        if path is None:
            self._notify("error", t("Screenshot non riuscito"),
                         t("Impossibile salvare l'immagine."))
            return
        self._notify("complete", t("Screenshot salvato"), str(path))
        self._ocr_thread = threading.Thread(
            target=self._ocr_worker, args=(path, generation),
            name="island-ocr", daemon=True)
        self._ocr_thread.start()

    def _ocr_worker(self, path, generation: int) -> None:
        try:
            if not capture.ocr_available():
                return
            text = capture.ocr_image(path)
        except Exception:
            return
        if text and text.strip():
            self._ocr_text.emit(generation, path, text)

    def _on_ocr_text(self, generation: int, path, text: str) -> None:
        # A slow OCR from an older screenshot must never win.
        if generation != self._ocr_generation:
            return
        if self.copy_ocr:
            try:
                QGuiApplication.clipboard().setText(text)
            except Exception:
                pass
            self._notify("complete", t("Testo riconosciuto/copiato"), str(path))
        else:
            self._notify("complete", t("Testo riconosciuto"), str(path))

    # --------------------------------------------------------------- recording
    def toggle_recording(self) -> None:
        if self._stopping:
            return
        if capture.recording():
            self._stopping = True
            self._stop_thread = threading.Thread(
                target=self._stop_worker, name="island-record-stop", daemon=True)
            self._stop_thread.start()
            return
        fps = 30
        try:
            value = float(self.island.cfg.get("record_fps", 30))
            fps = int(value) if math.isfinite(value) else 30
        except (AttributeError, TypeError, ValueError, OverflowError):
            fps = 30
        path = capture.start_recording(fps=fps)
        if path is None:
            self._record_timer.stop()
            self.recording_changed.emit(False)
            self._notify("error", t("Registrazione non disponibile"),
                         t("ffmpeg non trovato o registrazione già attiva."))
            return
        self._record_timer.start()
        self.recording_changed.emit(True)
        self._notify("complete", t("Registrazione avviata"), str(path))

    def _watch_recording(self) -> None:
        if self._stopping:
            return
        try:
            alive = capture.recording()
        except Exception:
            alive = False
        if alive:
            return
        self._record_timer.stop()
        try:
            capture.stop_recording()
        except Exception:
            pass
        self.recording_changed.emit(False)
        self._notify("error", t("Registrazione interrotta"),
                     t("ffmpeg si è chiuso prima del previsto."))

    def _stop_worker(self) -> None:
        try:
            path = capture.stop_recording()
        except Exception:
            path = None
        self._record_finished.emit(path)

    def _on_record_finished(self, path) -> None:
        self._stopping = False
        self._stop_thread = None
        self._record_timer.stop()
        self.recording_changed.emit(False)
        if path is None:
            self._notify("error", t("Registrazione non salvata"),
                         t("Nessun file registrato."))
            return
        self._notify("complete", t("Registrazione terminata"), str(path))

    # ---------------------------------------------------------------- shutdown
    def shutdown(self) -> None:
        self._shot_timer.stop()
        self._record_timer.stop()
        self._shot_pending = False
        thread = self._stop_thread
        try:
            if thread is not None and thread.is_alive():
                thread.join(8)
            elif capture.recording():
                capture.stop_recording()
        except Exception:
            pass
        self._stopping = False
        ocr = self._ocr_thread
        if ocr is not None and ocr.is_alive():
            ocr.join(2)
