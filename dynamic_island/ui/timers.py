"""Timer dialog: countdown presets, Pomodoro, stopwatch and the active list."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from ..i18n import t
from ..providers.timers import MAX_ACTIVE
from .dialogs import Dialog

PRESETS = ((5, "5 min"), (10, "10 min"), (25, "25 min"), (45, "45 min"))


def format_clock(seconds) -> str:
    try:
        value = float(seconds)
        total = max(0, int(round(value))) if math.isfinite(value) else 0
    except (TypeError, ValueError, OverflowError):
        total = 0
    return f"{total // 60:02d}:{total % 60:02d}"


def timer_text(entry: dict | None) -> str:
    """Short text for the panel row: time plus label, or the break phase."""
    if not isinstance(entry, dict):
        return t("Timer")
    kind = entry.get("kind")
    if kind == "pomodoro" and entry.get("phase") == "break":
        clock = format_clock(entry.get("remaining_s"))
        label = str(entry.get("label") or "").strip() or t("Pomodoro")
        return f"{clock} \u00b7 {label} \u00b7 {t('pausa')}"
    clock = format_clock(entry.get("elapsed_s") if kind == "stopwatch"
                         else entry.get("remaining_s"))
    label = str(entry.get("label") or "").strip()
    if not label:
        if kind == "stopwatch":
            label = t("Cronometro")
        elif kind == "pomodoro":
            label = t("Pomodoro")
        else:
            label = t("Timer")
    return f"{clock} \u00b7 {label}"


def timer_phase(entry: dict) -> str:
    if entry.get("kind") != "pomodoro":
        return ""
    return t("pausa") if entry.get("phase") == "break" else t("Lavoro")


def _label_for(entry: dict) -> str:
    label = str(entry.get("label") or "").strip()
    if label:
        return label
    kind = entry.get("kind")
    if kind == "stopwatch":
        return t("Cronometro")
    if kind == "pomodoro":
        return t("Pomodoro")
    return t("Timer")


class TimersDialog(Dialog):
    def __init__(self, hub, parent: QWidget | None = None):
        super().__init__(t("Timer"), parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.hub = hub
        self._rows: dict[str, dict] = {}
        self._ids: list[str] = []
        self.resize(540, 520)
        self.setMinimumSize(460, 400)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        presets = QHBoxLayout()
        presets.setSpacing(6)
        self.preset_buttons: list[QPushButton] = []
        for minutes, label in PRESETS:
            button = QPushButton(t(label))
            button.clicked.connect(
                lambda _checked=False, value=minutes: self._start_countdown(value))
            presets.addWidget(button)
            self.preset_buttons.append(button)
        presets.addStretch(1)
        root.addLayout(presets)

        custom = QHBoxLayout()
        custom.setSpacing(8)
        custom.addWidget(QLabel(t("Minuti")))
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 240)
        self.minutes.setValue(10)
        custom.addWidget(self.minutes)
        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText(t("Etichetta (facoltativa)"))
        custom.addWidget(self.label_edit, 1)
        self.start_button = QPushButton(t("Avvia"))
        self.start_button.clicked.connect(self._start_custom)
        custom.addWidget(self.start_button)
        root.addLayout(custom)

        modes = QHBoxLayout()
        modes.setSpacing(8)
        self.pomodoro_button = QPushButton(t("Pomodoro"))
        self.pomodoro_button.clicked.connect(self._start_pomodoro)
        self.stopwatch_button = QPushButton(t("Cronometro"))
        self.stopwatch_button.clicked.connect(self._start_stopwatch)
        modes.addWidget(self.pomodoro_button)
        modes.addWidget(self.stopwatch_button)
        modes.addStretch(1)
        root.addLayout(modes)

        self.limit_label = QLabel(t("Massimo 4 timer attivi"))
        self.limit_label.setProperty("muted", True)
        self.limit_label.hide()
        root.addWidget(self.limit_label)

        header = QLabel(t("Attivi"))
        header.setProperty("muted", True)
        root.addWidget(header)

        self.empty = QLabel(t("Nessun timer attivo"))
        self.empty.setProperty("muted", True)
        root.addWidget(self.empty)

        self._rows_box = QVBoxLayout()
        self._rows_box.setSpacing(6)
        root.addLayout(self._rows_box)
        root.addStretch(1)

        provider = self._provider()
        self._available = provider is not None
        if provider is not None:
            provider.updated.connect(self._refresh)
        else:
            self.empty.setText(t("Timer non disponibili"))
        for button in self.preset_buttons:
            button.setEnabled(self._available)
        self.start_button.setEnabled(self._available)
        self.pomodoro_button.setEnabled(self._available)
        self.stopwatch_button.setEnabled(self._available)
        self._refresh()

    # --------------------------------------------------------------- sources
    def _provider(self):
        return getattr(self.hub, "timers_provider", None)

    def _entries(self) -> list[dict]:
        provider = self._provider()
        if provider is not None:
            return provider.entries()
        return [e for e in getattr(self.hub, "timers", None) or []
                if isinstance(e, dict)]

    # --------------------------------------------------------------- actions
    def _start_countdown(self, minutes: int, label: str | None = None) -> None:
        provider = self._provider()
        if provider is None:
            return
        text = self.label_edit.text() if label is None else label
        provider.start_countdown(int(minutes) * 60, text)

    def _start_custom(self) -> None:
        self._start_countdown(self.minutes.value())

    def _start_pomodoro(self) -> None:
        provider = self._provider()
        if provider is not None:
            label = self.label_edit.text().strip() or t("Pomodoro")
            provider.start_pomodoro(25, 5, label)

    def _start_stopwatch(self) -> None:
        provider = self._provider()
        if provider is not None:
            provider.start_stopwatch(t("Cronometro"))

    def _toggle(self, entry_id: str) -> None:
        provider = self._provider()
        if provider is not None:
            provider.toggle_pause(entry_id)

    def _add_minutes(self, entry_id: str, delta: int) -> None:
        provider = self._provider()
        if provider is not None:
            provider.add_minutes(entry_id, delta)

    def _cancel(self, entry_id: str) -> None:
        provider = self._provider()
        if provider is not None:
            provider.cancel(entry_id)

    # ---------------------------------------------------------------- render
    def _refresh(self) -> None:
        entries = self._entries()
        ids = [str(e.get("id") or "") for e in entries]
        if ids != self._ids:
            self._build(entries)
        else:
            for entry in entries:
                self._update_row(entry)
        self.empty.setVisible(not entries)
        self._update_controls(len(entries) >= MAX_ACTIVE)

    def _update_controls(self, at_limit: bool) -> None:
        enabled = self._available and not at_limit
        for button in self.preset_buttons + [
                self.start_button, self.pomodoro_button, self.stopwatch_button]:
            button.setEnabled(enabled)
        self.limit_label.setVisible(at_limit)

    def _build(self, entries: list[dict]) -> None:
        while self._rows_box.count():
            item = self._rows_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._rows = {}
        self._ids = [str(e.get("id") or "") for e in entries]
        for entry in entries:
            self._rows_box.addWidget(self._make_row(entry))
        for entry in entries:
            self._update_row(entry)

    def _make_row(self, entry: dict) -> QWidget:
        entry_id = str(entry.get("id") or "")
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(8)

        text_box = QVBoxLayout()
        text_box.setSpacing(1)
        title = QLabel(_label_for(entry))
        title.setStyleSheet("font-weight: 600;")
        detail = QLabel()
        detail.setProperty("muted", True)
        text_box.addWidget(title)
        text_box.addWidget(detail)
        row.addLayout(text_box, 1)

        pause = QPushButton()
        pause.clicked.connect(lambda _checked=False, eid=entry_id: self._toggle(eid))
        plus = QPushButton(t("+5 min"))
        plus.clicked.connect(
            lambda _checked=False, eid=entry_id: self._add_minutes(eid, 5))
        minus = QPushButton(t("-5 min"))
        minus.clicked.connect(
            lambda _checked=False, eid=entry_id: self._add_minutes(eid, -5))
        cancel = QPushButton(t("Annulla"))
        cancel.setToolTip(t("Annulla timer"))
        cancel.clicked.connect(lambda _checked=False, eid=entry_id: self._cancel(eid))
        for button in (pause, plus, minus, cancel):
            row.addWidget(button)

        self._rows[entry_id] = {
            "title": title, "detail": detail, "pause": pause,
            "plus": plus, "minus": minus,
        }
        return widget

    def _update_row(self, entry: dict) -> None:
        row = self._rows.get(str(entry.get("id") or ""))
        if row is None:
            return
        kind = entry.get("kind")
        row["title"].setText(_label_for(entry))
        clock = format_clock(entry.get("elapsed_s") if kind == "stopwatch"
                             else entry.get("remaining_s"))
        phase = timer_phase(entry)
        row["detail"].setText(f"{clock} \u00b7 {phase}" if phase else clock)
        row["pause"].setText(t("Riprendi") if entry.get("paused") else t("Pausa"))
        adjustable = kind != "stopwatch"
        row["plus"].setEnabled(adjustable)
        row["minus"].setEnabled(adjustable)
