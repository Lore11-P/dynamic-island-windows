"""Settings dialog: appearance, panel sections, behaviour and content sources."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractSpinBox, QCheckBox, QComboBox, QFormLayout,
                               QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget)

from .. import autostart, config, platform, theme
from ..i18n import set_language, t
from ..version import __version__
from .command import parse_hotkey, probe_hotkey
from .dialogs import Dialog

PANEL_ITEMS = (
    ("show_downloads", "Download"),
    ("show_steam", "Steam"),
    ("show_agents", "Agenti"),
    ("show_external_agents", "Agenti esterni"),
    ("show_workmap", "Mappa del lavoro"),
    ("show_bluetooth", "Bluetooth"),
    ("show_opencode", "OpenCode"),
    ("show_system", "Sistema"),
    ("show_processes", "Processi"),
    ("show_weather", "Meteo"),
    ("show_notifications", "Notifiche"),
    ("show_clipboard", "Appunti"),
    ("show_timers", "Timer"),
    ("show_lyrics", "Testi brano"),
    ("show_battery", "Batteria"),
    ("show_volume_hud", "Volume HUD"),
    ("show_quotas", "Quote"),
    ("show_calendar_events", "Eventi calendario"),
    ("show_approvals", "Approvazioni"),
)

# All former pending controls are live; the set is kept for future batches.
PENDING_KEYS: set[str] = set()

AUTO_HIDE = (
    ("30 secondi", 30000),
    ("1 minuto", 60000),
    ("2 minuti", 120000),
    ("5 minuti", 300000),
    ("Mai", 0),
)


def _int(value, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return int(fallback)


def _select(combo: QComboBox, value) -> None:
    index = combo.findData(value)
    combo.setCurrentIndex(index if index >= 0 else 0)


def _select_kept(combo: QComboBox, value, label: str) -> None:
    """Keep an unknown current value by adding an item for it."""
    index = combo.findData(value)
    if index < 0:
        combo.addItem(label, value)
        index = combo.count() - 1
    combo.setCurrentIndex(index)


def _spin(low: int, high: int, value, suffix: str = "",
          default: int | None = None) -> QSpinBox:
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(_int(value, low if default is None else default))
    box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    if suffix:
        box.setSuffix(suffix)
    return box


def _suffix(text: str) -> str:
    return f"{text} ({t('prossimamente')})"


def _pending(widget):
    widget.setEnabled(False)
    widget.setToolTip(t("Disponibile in un prossimo aggiornamento"))
    return widget


def _form(box: QGroupBox) -> QFormLayout:
    form = QFormLayout(box)
    form.setContentsMargins(12, 18, 12, 12)
    form.setHorizontalSpacing(14)
    form.setVerticalSpacing(8)
    return form


class SettingsDialog(Dialog):
    saved = Signal(dict)

    def __init__(self, cfg: dict, parent: QWidget | None = None, hub=None):
        super().__init__(t("Impostazioni"), parent)
        self.cfg = cfg
        self.hub = hub
        self._saved = False
        width, height, min_width = 620, 700, 560
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            width = min(width, max(420, available.width() - 24))
            height = min(height, max(320, available.height() - 24))
            min_width = min(min_width, max(420, available.width() - 24))
        self.setMinimumWidth(min_width)
        self.resize(width, height)

        try:
            self._autostart_initial = bool(autostart.is_enabled())
        except Exception:
            self._autostart_initial = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 12)
        root.setSpacing(10)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(2, 2, 8, 2)
        body.setSpacing(12)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        body.addWidget(self._appearance(cfg))
        body.addWidget(self._panel(cfg))
        body.addWidget(self._behaviour(cfg))
        body.addWidget(self._content(cfg))
        body.addWidget(self._approvals(cfg))
        body.addWidget(self._startup())
        body.addWidget(self._updates(cfg))
        body.addStretch(1)

        footer = QHBoxLayout()
        note = QLabel(t("Tema e lingua si applicano subito; quote, calendario "
                        "e approvazioni richiedono il riavvio. Le voci "
                        "disattivate arrivano con i prossimi aggiornamenti."))
        note.setProperty("muted", True)
        note.setWordWrap(True)
        footer.addWidget(note, 1)
        cancel = QPushButton(t("Annulla"))
        cancel.clicked.connect(self.reject)
        save = QPushButton(t("Salva"))
        save.setDefault(True)
        save.clicked.connect(self.save)
        footer.addWidget(cancel)
        footer.addWidget(save)
        root.addLayout(footer)

    def _appearance(self, cfg: dict) -> QGroupBox:
        box = QGroupBox(t("Aspetto"))
        form = _form(box)

        self.theme_combo = QComboBox()
        for key, label in (("notte", "Notte"), ("chiaro", "Chiaro"), ("vetro", "Vetro")):
            self.theme_combo.addItem(t(label), key)
        _select(self.theme_combo, cfg.get("theme") or "notte")
        form.addRow(t("Tema"), self.theme_combo)

        self.language_combo = QComboBox()
        self.language_combo.addItem("Italiano", "it")
        self.language_combo.addItem("English", "en")
        _select(self.language_combo, cfg.get("language") or "it")
        form.addRow(t("Lingua"), self.language_combo)
        return box

    def _panel(self, cfg: dict) -> QGroupBox:
        box = QGroupBox(t("Pannello"))
        layout = QVBoxLayout(box)
        layout.setContentsMargins(12, 18, 12, 12)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.panel_checks: dict[str, QCheckBox] = {}
        for index, (key, label) in enumerate(PANEL_ITEMS):
            if key in PENDING_KEYS:
                check = QCheckBox(_suffix(t(label)))
                _pending(check)
            else:
                check = QCheckBox(t(label))
            check.setChecked(bool(cfg.get(key, config.DEFAULT_CONFIG.get(key, True))))
            self.panel_checks[key] = check
            grid.addWidget(check, index // 2, index % 2)
        for column in range(2):
            grid.setColumnStretch(column, 1)
        layout.addLayout(grid)
        return box

    def _behaviour(self, cfg: dict) -> QGroupBox:
        box = QGroupBox(t("Comportamento"))
        form = _form(box)

        self.auto_hide_combo = QComboBox()
        for label, ms in AUTO_HIDE:
            self.auto_hide_combo.addItem(t(label), ms)
        auto_ms = _int(cfg.get("auto_hide_ms"), config.DEFAULT_CONFIG["auto_hide_ms"])
        _select_kept(self.auto_hide_combo, auto_ms, f"{auto_ms / 1000:g} s")
        form.addRow(t("Nascondi dopo"), self.auto_hide_combo)

        self.top_offset = _spin(0, 60, cfg.get("top_offset", 10), " px",
                                config.DEFAULT_CONFIG["top_offset"])
        form.addRow(t("Distanza dal bordo"), self.top_offset)

        self.hover_expand_ms = _spin(0, 1000, cfg.get("hover_expand_ms", 160), " ms",
                                     config.DEFAULT_CONFIG["hover_expand_ms"])
        form.addRow(t("Ritardo espansione"), self.hover_expand_ms)

        self.hover_collapse_ms = _spin(0, 2000, cfg.get("hover_collapse_ms", 480), " ms",
                                       config.DEFAULT_CONFIG["hover_collapse_ms"])
        form.addRow(t("Ritardo chiusura"), self.hover_collapse_ms)

        self.hotzone_px = _spin(0, 40, cfg.get("hotzone_px", 10), " px",
                                config.DEFAULT_CONFIG["hotzone_px"])
        form.addRow(t("Altezza hotzone"), self.hotzone_px)

        self.max_calendar_rows = _spin(
            1, 6, cfg.get("max_calendar_rows", 3),
            default=config.DEFAULT_CONFIG["max_calendar_rows"])
        form.addRow(t("Righe calendario"), self.max_calendar_rows)

        self.notification_rows = _spin(
            5, 100, cfg.get("notification_rows", 30),
            default=config.DEFAULT_CONFIG["notification_rows"])
        form.addRow(t("Righe notifiche"), self.notification_rows)
        self.notifications_disclosure = QLabel(t(
            "La cronologia delle notifiche viene letta localmente da Windows "
            "e non lascia il PC."))
        self.notifications_disclosure.setProperty("muted", True)
        self.notifications_disclosure.setWordWrap(True)
        form.addRow(self.notifications_disclosure)

        self.clipboard_max = _spin(
            5, 200, cfg.get("clipboard_max", 60),
            default=config.DEFAULT_CONFIG["clipboard_max"])
        form.addRow(t("Elementi appunti"), self.clipboard_max)
        self.clipboard_disclosure = QLabel(t(
            "La cronologia resta su questo PC e non è cifrata; i gestori di "
            "password sono esclusi."))
        self.clipboard_disclosure.setProperty("muted", True)
        self.clipboard_disclosure.setWordWrap(True)
        form.addRow(self.clipboard_disclosure)
        return box

    def _content(self, cfg: dict) -> QGroupBox:
        box = QGroupBox(t("Contenuti"))
        form = _form(box)

        self.weather_city_edit = QLineEdit(str(cfg.get("weather_city") or ""))
        self.weather_city_edit.setPlaceholderText(t("Città (vuoto = automatico)"))
        form.addRow(t("Città meteo"), self.weather_city_edit)

        self.calendar_ics_edit = QLineEdit(str(cfg.get("calendar_ics") or ""))
        self.calendar_ics_edit.setPlaceholderText(t("file .ics o URL https://"))
        self.calendar_ics_edit.setProperty("path", True)
        form.addRow(t("Calendario ICS"), self.calendar_ics_edit)

        self.command_hotkey_edit = QLineEdit(
            str(cfg.get("command_hotkey") or config.DEFAULT_CONFIG["command_hotkey"])
        )
        self.command_hotkey_edit.setProperty("path", True)
        self.command_hotkey_edit.setPlaceholderText("ctrl+alt+space")
        self.command_hotkey_edit.textChanged.connect(self._validate_hotkey)
        form.addRow(t("Scorciatoia comandi"), self.command_hotkey_edit)

        self.hotkey_error = QLabel()
        self.hotkey_error.setWordWrap(True)
        self.hotkey_error.setStyleSheet(f"color: {theme.RED.name()};")
        self.hotkey_error.hide()
        form.addRow(self.hotkey_error)

        self.record_fps_combo = QComboBox()
        for fps in (15, 30, 60):
            self.record_fps_combo.addItem(f"{fps} fps", fps)
        record_fps = _int(cfg.get("record_fps"), 30)
        if record_fps not in (15, 30, 60):
            record_fps = 30
        _select(self.record_fps_combo, record_fps)
        form.addRow(t("FPS registrazione"), self.record_fps_combo)

        self.ocr_copy_check = QCheckBox(t("Copia testo OCR"))
        self.ocr_copy_check.setChecked(bool(cfg.get("ocr_copy", False)))
        form.addRow(self.ocr_copy_check)

        capture_note = QLabel(t(
            "La registrazione \u00e8 solo video; l'OCR \u00e8 opzionale. "
            "Il collegamento telefono usa la LAN via HTTP."))
        capture_note.setProperty("muted", True)
        capture_note.setWordWrap(True)
        form.addRow(capture_note)
        self._validate_hotkey()
        return box

    def _validate_hotkey(self) -> bool:
        valid = parse_hotkey(self.command_hotkey_edit.text()) is not None
        self.hotkey_error.setText(
            "" if valid else t("Scorciatoia non valida (es. ctrl+alt+space)."))
        self.hotkey_error.setVisible(not valid)
        return valid

    def _approvals(self, cfg: dict) -> QGroupBox:
        box = QGroupBox(t("Approvazioni"))
        form = _form(box)

        self.approvals_port = _spin(
            1, 65535, cfg.get("approvals_port", 8766),
            default=config.DEFAULT_CONFIG["approvals_port"])
        form.addRow(t("Porta approvazioni"), self.approvals_port)

        self.approvals_timeout = _spin(
            30, 55, cfg.get("approvals_timeout_s", 45), " s", default=45)
        form.addRow(t("Timeout approvazioni"), self.approvals_timeout)
        timeout_note = QLabel(t("Il timeout effettivo \u00e8 al massimo ~49 s: "
                                "il client interrompe prima."))
        timeout_note.setProperty("muted", True)
        timeout_note.setWordWrap(True)
        form.addRow(timeout_note)

        note = QLabel(t("Le approvazioni ascoltano solo 127.0.0.1; "
                        "il token resta locale."))
        note.setProperty("muted", True)
        note.setWordWrap(True)
        form.addRow(note)

        restart_note = QLabel(t("Le modifiche a porta e timeout delle "
                                "approvazioni richiedono il riavvio."))
        restart_note.setProperty("muted", True)
        restart_note.setWordWrap(True)
        form.addRow(restart_note)

        frozen = bool(getattr(sys, "frozen", False))
        server_error = str(getattr(self.hub, "approvals_error", "") or "")
        self.hook_button = QPushButton(t("Hook Claude Code"))
        self.hook_button.clicked.connect(self._install_hook)
        self.hook_button.setEnabled(not frozen)
        form.addRow(self.hook_button)
        if frozen:
            frozen_note = QLabel(t(
                "L'installazione dell'hook non \u00e8 disponibile nella build "
                "pacchettizzata."))
            frozen_note.setProperty("muted", True)
            frozen_note.setWordWrap(True)
            form.addRow(frozen_note)
        elif server_error:
            error_note = QLabel(f"{t('Approvazioni non disponibili')}: {server_error}")
            error_note.setProperty("muted", True)
            error_note.setWordWrap(True)
            form.addRow(error_note)
        else:
            claude_dir = Path(os.path.expanduser(
                os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"))
            install_note = QLabel(t(
                "Riavvia Claude Code dopo l'installazione. File: {path}").format(
                    path=claude_dir / "settings.json"))
            install_note.setProperty("muted", True)
            install_note.setWordWrap(True)
            form.addRow(install_note)

        plugin_note = QLabel(t(
            "Per OpenCode 2.x aggiungi plugins/opencode-v2 alla chiave "
            "plugins della config globale e ricarica. Per OpenCode 1.x "
            "resta lo script legacy."))
        plugin_note.setProperty("muted", True)
        plugin_note.setWordWrap(True)
        form.addRow(plugin_note)

        self.scripts_button = QPushButton(t("Apri cartella script"))
        self.scripts_button.clicked.connect(
            lambda: platform.open_path(str(config.SCRIPTS_DIR)))
        form.addRow(self.scripts_button)
        return box

    def _install_hook(self) -> None:
        if self.hub is None:
            QMessageBox.warning(self, t("Hook Claude Code"),
                                t("Approvazioni non disponibili"))
            return
        answer = QMessageBox.question(
            self, t("Hook Claude Code"),
            t("Scrive ~/.claude/settings.json con backup. Continuare?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            ok, message = self.hub.install_claude_hook()
        except Exception as exc:
            ok, message = False, str(exc)
        if ok:
            QMessageBox.information(self, t("Hook Claude Code"), message)
        else:
            QMessageBox.warning(self, t("Hook Claude Code"), message)

    def _startup(self) -> QGroupBox:
        box = QGroupBox(t("Avvio"))
        layout = QVBoxLayout(box)
        layout.setContentsMargins(12, 18, 12, 12)
        self.autostart_check = QCheckBox(t("Avvia all'accensione"))
        self.autostart_check.setChecked(self._autostart_initial)
        layout.addWidget(self.autostart_check)
        return box

    def _updates(self, cfg: dict) -> QGroupBox:
        box = QGroupBox(t("Aggiornamenti"))
        layout = QVBoxLayout(box)
        layout.setContentsMargins(12, 18, 12, 12)
        self.auto_update_check = QCheckBox(t("Controlla aggiornamenti all'avvio"))
        self.auto_update_check.setChecked(bool(cfg.get("auto_update_check", True)))
        layout.addWidget(self.auto_update_check)

        form = QFormLayout()
        form.setContentsMargins(0, 8, 0, 0)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        self.update_check_hours = _spin(
            1, 168, cfg.get("update_check_hours", 12), " h",
            config.DEFAULT_CONFIG["update_check_hours"])
        form.addRow(t("Intervallo controllo"), self.update_check_hours)
        version_label = QLabel(f"Dynamic Island v{__version__}")
        version_label.setProperty("muted", True)
        form.addRow(t("Versione"), version_label)
        layout.addLayout(form)
        return box

    def save(self) -> None:
        if self._saved:
            return
        cfg = self.cfg
        language = str(self.language_combo.currentData() or "it")
        hotkey = self.command_hotkey_edit.text().strip()
        if not self._validate_hotkey():
            QMessageBox.warning(
                self, t("Scorciatoia comandi"),
                t("Scorciatoia non valida (es. ctrl+alt+space)."))
            self.command_hotkey_edit.setFocus()
            return
        active = str(cfg.get("command_hotkey") or "").strip()
        active_pair = parse_hotkey(active) if active else None
        same_key = active_pair is not None and parse_hotkey(hotkey) == active_pair
        if hotkey != active and not same_key:
            try:
                available = probe_hotkey(hotkey)
            except Exception:
                available = False
            if not available:
                message = t("Scorciatoia già in uso da un altro programma.")
                self.hotkey_error.setText(message)
                self.hotkey_error.show()
                QMessageBox.warning(self, t("Scorciatoia comandi"), message)
                self.command_hotkey_edit.setFocus()
                return
        cfg["theme"] = str(self.theme_combo.currentData() or "notte")
        cfg["language"] = language
        cfg["weather_city"] = self.weather_city_edit.text().strip()
        cfg["calendar_ics"] = self.calendar_ics_edit.text().strip()
        cfg["command_hotkey"] = hotkey

        for key, check in self.panel_checks.items():
            cfg[key] = bool(check.isChecked())

        cfg["auto_hide_ms"] = _int(self.auto_hide_combo.currentData(),
                                   config.DEFAULT_CONFIG["auto_hide_ms"])
        cfg["auto_update_check"] = bool(self.auto_update_check.isChecked())
        cfg["update_check_hours"] = _int(self.update_check_hours.value(),
                                         config.DEFAULT_CONFIG["update_check_hours"])
        for key, box in (
            ("top_offset", self.top_offset),
            ("hover_expand_ms", self.hover_expand_ms),
            ("hover_collapse_ms", self.hover_collapse_ms),
            ("hotzone_px", self.hotzone_px),
            ("max_calendar_rows", self.max_calendar_rows),
            ("notification_rows", self.notification_rows),
            ("clipboard_max", self.clipboard_max),
        ):
            cfg[key] = _int(box.value(), config.DEFAULT_CONFIG[key])
        cfg["record_fps"] = _int(self.record_fps_combo.currentData(), 30)
        cfg["ocr_copy"] = bool(self.ocr_copy_check.isChecked())
        cfg["approvals_port"] = _int(
            self.approvals_port.value(), config.DEFAULT_CONFIG["approvals_port"])
        cfg["approvals_timeout_s"] = _int(
            self.approvals_timeout.value(),
            config.DEFAULT_CONFIG["approvals_timeout_s"])

        desired = bool(self.autostart_check.isChecked())
        if desired != self._autostart_initial:
            try:
                ok = bool(autostart.set_enabled(desired))
            except Exception:
                ok = False
            if not ok:
                try:
                    desired = bool(autostart.is_enabled())
                except Exception:
                    desired = False
                self.autostart_check.setChecked(desired)
                QMessageBox.warning(
                    self, t("Avvio automatico"),
                    t("Impossibile aggiornare l'avvio automatico"),
                )
        cfg["autostart"] = desired

        self._saved = True
        config.save_config(cfg)
        set_language(language)
        self.saved.emit(cfg)
        self.accept()
