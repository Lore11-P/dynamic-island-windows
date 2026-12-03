"""Phone transfer dialog: QR, LAN link and the shelf file list.

The LAN server runs only while this window is open; uploads arrive on an HTTP
worker thread and are handed to the shelf through a queued Qt signal.
"""
from __future__ import annotations

import os
import urllib.parse
from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QVBoxLayout, QWidget)

from .. import platform, theme
from ..i18n import t
from ..transfer import TransferServer
from .dialogs import Dialog

QR_SIZE = 220


def _qr_pixmap(png: bytes, size: int = QR_SIZE) -> QPixmap:
    """QR PNG on a white canvas, so the quiet zone survives any theme."""
    pixmap = QPixmap()
    if not png or not pixmap.loadFromData(png):
        return QPixmap()
    pad = max(8, size // 24)
    canvas = QPixmap(size, size)
    canvas.fill(QColor("#ffffff"))
    scaled = pixmap.scaled(
        size - 2 * pad, size - 2 * pad,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    painter = QPainter(canvas)
    painter.drawPixmap((size - scaled.width()) // 2,
                       (size - scaled.height()) // 2, scaled)
    painter.end()
    return canvas


class TransferDialog(Dialog):
    """One transfer session per opening; closing the window stops the server."""

    uploaded = Signal(str)
    _upload_ready = Signal(int, str)

    def __init__(self, hub, parent: QWidget | None = None,
                 server_factory: Callable[[], TransferServer] | None = None):
        super().__init__(t("Telefono"), parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        # A 10-minute LAN session must not freeze every other app window.
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.hub = hub
        self._factory = server_factory or TransferServer
        self._server: TransferServer | None = None
        self._activated = False
        self._state = "idle"
        self._session = 0
        self._accept_uploads = False
        self.resize(480, 620)
        self.setMinimumSize(420, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        intro = QLabel(t("Invia file all'isola o scarica quelli presenti."))
        intro.setProperty("muted", True)
        intro.setWordWrap(True)
        root.addWidget(intro)

        self.host_box = QWidget()
        host_row = QHBoxLayout(self.host_box)
        host_row.setContentsMargins(0, 0, 0, 0)
        host_row.setSpacing(8)
        host_label = QLabel(t("Indirizzo di rete"))
        host_label.setProperty("muted", True)
        self.host_combo = QComboBox()
        self.host_combo.setEditable(True)
        self.host_combo.setMinimumContentsLength(15)
        self.host_combo.currentTextChanged.connect(self._on_host_changed)
        host_row.addWidget(host_label)
        host_row.addWidget(self.host_combo, 1)
        self.host_box.hide()
        root.addWidget(self.host_box)

        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr.setFixedSize(QR_SIZE, QR_SIZE)
        self.qr.setStyleSheet("background: #ffffff; border-radius: 10px;")
        root.addWidget(self.qr, 0, Qt.AlignmentFlag.AlignHCenter)

        self.qr_hint = QLabel(t("QR non disponibile: usa il link."))
        self.qr_hint.setProperty("muted", True)
        self.qr_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_hint.setWordWrap(True)
        self.qr_hint.hide()
        root.addWidget(self.qr_hint)

        link_row = QHBoxLayout()
        link_row.setSpacing(8)
        self.url_edit = QLineEdit()
        self.url_edit.setReadOnly(True)
        self.url_edit.setProperty("path", True)
        link_row.addWidget(self.url_edit, 1)
        self.copy_button = QPushButton(t("Copia link"))
        self.copy_button.clicked.connect(self._copy_link)
        link_row.addWidget(self.copy_button)
        root.addLayout(link_row)

        meta = QHBoxLayout()
        meta.setSpacing(8)
        self.countdown = QLabel()
        self.countdown.setProperty("muted", True)
        self.restart_button = QPushButton(t("Riavvia"))
        self.restart_button.clicked.connect(self._restart)
        self.restart_button.hide()
        meta.addWidget(self.countdown, 1)
        meta.addWidget(self.restart_button)
        root.addLayout(meta)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.hide()
        root.addWidget(self.status)

        files_row = QHBoxLayout()
        files_row.setSpacing(8)
        files_title = QLabel(t("File sull'isola"))
        files_title.setProperty("muted", True)
        self.refresh_button = QPushButton(t("Aggiorna"))
        self.refresh_button.clicked.connect(self._refresh_files)
        files_row.addWidget(files_title)
        files_row.addStretch(1)
        files_row.addWidget(self.refresh_button)
        root.addLayout(files_row)

        self.file_list = QListWidget()
        self.file_list.setWordWrap(True)
        self.empty = QLabel(t("Nessun file sull'isola."))
        self.empty.setProperty("muted", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.file_list, 1)
        root.addWidget(self.empty, 1)

        note = QLabel(t("Stessa Wi-Fi \u00b7 link valido 10 minuti \u00b7 "
                        "server attivo solo con questa finestra aperta"))
        note.setProperty("muted", True)
        note.setWordWrap(True)
        root.addWidget(note)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.open_button = QPushButton(t("Apri pagina"))
        self.open_button.clicked.connect(self._open_page)
        self.close_button = QPushButton(t("Chiudi"))
        self.close_button.clicked.connect(self.reject)
        footer.addWidget(self.open_button)
        footer.addStretch(1)
        footer.addWidget(self.close_button)
        root.addLayout(footer)

        self.uploaded.connect(self._on_uploaded)
        self._upload_ready.connect(self._on_upload_ready)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._set_enabled(False)

    # ------------------------------------------------------------- lifecycle
    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._activated:
            self._activated = True
            self._start_session()

    def closeEvent(self, event) -> None:
        self._stop_server()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._stop_server()
        super().done(result)

    def _start_session(self) -> None:
        self._stop_server()
        self._state = "idle"
        session = self._session
        try:
            server = self._factory()
        except Exception:
            server = None
        if server is None:
            self._fail_start()
            return
        self._server = server
        server.on_upload = lambda path: self._bridge_upload(session, path)
        try:
            started = bool(server.start())
        except Exception:
            started = False
        if not started:
            self._fail_start()
            return

        self._state = "running"
        self._accept_uploads = True
        self.status.hide()
        self.restart_button.hide()
        self._populate_hosts(server)
        self._set_enabled(True)
        self._refresh_files()
        self._timer.start()
        self._tick()

    def _stop_server(self) -> None:
        server, self._server = self._server, None
        self._accept_uploads = False
        self._session += 1
        self._timer.stop()
        if server is not None:
            try:
                server.stop()
            except Exception:
                pass

    def _populate_hosts(self, server) -> None:
        hosts: list[str] = []
        getter = getattr(server, "addresses", None)
        if callable(getter):
            try:
                hosts = [str(item) for item in (getter() or []) if str(item).strip()]
            except Exception:
                hosts = []
        current = ""
        try:
            current = urllib.parse.urlsplit(server.url()).hostname or ""
        except Exception:
            pass
        if current and current not in hosts:
            hosts.insert(0, current)
        self.host_combo.blockSignals(True)
        self.host_combo.clear()
        for host in hosts:
            self.host_combo.addItem(host, host)
        index = self.host_combo.findData(current)
        if index < 0:
            index = 0
        if hosts:
            self.host_combo.setCurrentIndex(index)
        self.host_combo.blockSignals(False)
        self.host_box.setVisible(bool(hosts))
        if hosts:
            self._apply_host(hosts[index] if index < len(hosts) else hosts[0])
        else:
            self._refresh_link()

    def _on_host_changed(self, text: str) -> None:
        self._apply_host(text)

    def _apply_host(self, host: str) -> None:
        value = str(host or "").strip()
        if not value or self._server is None:
            return
        setter = getattr(self._server, "set_host", None)
        if callable(setter):
            try:
                setter(value)
            except Exception:
                return
        self._refresh_link()

    def _refresh_link(self) -> None:
        if self._server is None:
            return
        try:
            url = self._server.url()
        except Exception:
            url = ""
        self.url_edit.setText(url)
        self.url_edit.setCursorPosition(0)
        self._set_qr(self._server)

    # ---------------------------------------------------------------- state
    def _fail_start(self) -> None:
        self._stop_server()
        self._state = "failed"
        self._set_enabled(False)
        self.host_box.hide()
        self.url_edit.clear()
        self.qr.clear()
        self.qr.hide()
        self.qr_hint.hide()
        self.countdown.clear()
        self.restart_button.show()
        self.file_list.clear()
        self.file_list.hide()
        self.empty.show()
        self._set_status(t("Impossibile avviare il server di trasferimento."),
                         theme.RED)

    def _expire(self) -> None:
        if self._state != "running":
            return
        self._state = "expired"
        self._stop_server()
        self._set_enabled(False)
        self.host_box.hide()
        self.url_edit.clear()
        self.qr.clear()
        self.qr.hide()
        self.qr_hint.hide()
        self.countdown.clear()
        self.restart_button.show()
        self._set_status(t("Sessione scaduta"), theme.RED)

    def _restart(self) -> None:
        self._start_session()

    def _tick(self) -> None:
        if self._state != "running" or self._server is None:
            return
        try:
            left = float(self._server.remaining())
        except Exception:
            left = 0.0
        if left <= 0:
            self._expire()
        else:
            self.countdown.setText(f"{t('Scade tra')} {theme.format_clock(left)}")

    # --------------------------------------------------------------- uploads
    def _bridge_upload(self, session: int, path: str) -> None:
        # Runs on the HTTP worker thread; the signal hops to the GUI thread.
        if session != self._session:
            return
        self._upload_ready.emit(session, str(path))

    def _on_upload_ready(self, session: int, path: str) -> None:
        if session != self._session or not self._accept_uploads:
            return
        self.uploaded.emit(path)

    def _on_uploaded(self, path: str) -> None:
        if not path or not self._accept_uploads or self._server is None:
            return
        try:
            self.hub.add_files([path])
        except Exception:
            pass
        name = os.path.basename(path) or path
        self._set_status(f"{t('File ricevuto:')} {name}", theme.GREEN)
        self._refresh_files()

    # ---------------------------------------------------------------- views
    def _set_qr(self, server) -> None:
        try:
            png = server.qr_png()
        except Exception:
            png = b""
        pixmap = _qr_pixmap(png or b"")
        if pixmap.isNull():
            self.qr.clear()
            self.qr.hide()
            self.qr_hint.show()
            return
        self.qr.setPixmap(pixmap)
        self.qr.show()
        self.qr_hint.hide()

    def _refresh_files(self) -> None:
        files: list[dict] = []
        if self._server is not None:
            try:
                files = [item for item in self._server.files()
                         if isinstance(item, dict)]
            except Exception:
                files = []
        self.file_list.clear()
        for item in files:
            name = str(item.get("name") or "")
            size = theme.format_bytes(item.get("size") or 0)
            row = QListWidgetItem(
                f"{name}\n{size} \u00b7 "
                f"{t('Scaricabile dalla pagina del telefono')}")
            row.setToolTip(name)
            self.file_list.addItem(row)
        self.file_list.setVisible(bool(files))
        self.empty.setVisible(not files)

    def _set_status(self, text: str, color: QColor) -> None:
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {QColor(color).name()};")
        self.status.show()

    def _set_enabled(self, enabled: bool) -> None:
        for widget in (self.host_combo, self.url_edit, self.copy_button,
                       self.open_button, self.refresh_button):
            widget.setEnabled(enabled)

    # --------------------------------------------------------------- actions
    def _copy_link(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            return
        try:
            QApplication.clipboard().setText(url)
        except Exception:
            return
        self._set_status(t("Link copiato"), theme.GREEN)

    def _open_page(self) -> None:
        url = self.url_edit.text().strip()
        if url:
            platform.open_url(url)
