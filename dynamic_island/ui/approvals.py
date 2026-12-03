"""Pending agent approvals: allow, deny or deny all from a non-modal dialog."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QTextLayout, QTextOption
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QStyledItemDelegate,
                               QStyleOptionViewItem, QVBoxLayout, QWidget)

from .. import theme
from ..i18n import t
from .dialogs import Dialog


def _clean(value, limit: int = 200) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _number(value, fallback: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _css(color) -> str:
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {color.alpha()})"


def _details_stylesheet() -> str:
    return f"""
QPlainTextEdit {{
    background-color: {_css(theme.alpha(theme.TEXT, 14))};
    border: 1px solid {_css(theme.alpha(theme.TEXT, 34))};
    border-radius: 6px;
    color: {_css(theme.TEXT)};
    selection-background-color: {_css(theme.ACCENT)};
    selection-color: {_css(theme.BG_MID)};
    font-family: Consolas, "Courier New", monospace;
    font-size: 11px;
    padding: 4px;
}}
"""


def _unavailable_detail(error) -> str:
    text = str(error or "").lower()
    if any(token in text for token in (
            "10048", "address already in use", "already in use",
            "in uso", "occupat")):
        return t("server non attivo (porta occupata)")
    return t("server non attivo")


class _WrapDelegate(QStyledItemDelegate):
    """Wrap even unbroken commands, so the tail stays readable in the list."""

    def __init__(self, view):
        super().__init__(view)
        self._view = view

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        option.features |= QStyleOptionViewItem.ViewItemFeature.WrapText
        option.textElideMode = Qt.TextElideMode.ElideNone

    def _wrapped_height(self, text: str, width: int, font) -> int:
        layout = QTextLayout(text, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        total = 0
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(1, width))
            total += line.height()
        layout.endLayout()
        return total

    def sizeHint(self, option, index) -> QSize:
        width = max(1, self._view.viewport().width() - 16)
        font = self._view.font()
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        height = max(QFontMetrics(font).height(),
                     self._wrapped_height(text, width, font))
        return QSize(width + 16, int(math.ceil(height)) + 8)


class ApprovalsDialog(Dialog):
    """Time-sensitive queue: the island opens it non-modally on new requests."""

    def __init__(self, hub, parent: QWidget | None = None):
        super().__init__(t("Approvazioni"), parent)
        self.hub = hub
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.resize(540, 480)
        self.setMinimumSize(440, 340)
        self._signature: tuple | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(8)

        self.list = QListWidget()
        self.list.setSpacing(2)
        self.list.setWordWrap(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.list.setItemDelegate(_WrapDelegate(self.list))
        self.list.itemSelectionChanged.connect(self._on_selection)
        root.addWidget(self.list, 3)

        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.details.setMinimumHeight(88)
        self.details.setTabChangesFocus(True)
        self.details.setStyleSheet(_details_stylesheet())
        root.addWidget(self.details, 2)

        self.empty = QLabel(t("Nessuna richiesta in attesa"))
        self.empty.setProperty("muted", True)
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.hide()
        root.addWidget(self.empty, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.allow_button = QPushButton(t("Consenti"))
        self.allow_button.clicked.connect(self._allow)
        self.deny_button = QPushButton(t("Nega"))
        self.deny_button.clicked.connect(self._deny)
        self.deny_all_button = QPushButton(t("Nega tutte"))
        self.deny_all_button.clicked.connect(self._deny_all)
        footer.addWidget(self.allow_button)
        footer.addWidget(self.deny_button)
        footer.addStretch(1)
        footer.addWidget(self.deny_all_button)
        root.addLayout(footer)

        self.status = QLabel()
        self.status.setProperty("muted", True)
        self.status.setWordWrap(True)
        self.status.hide()
        root.addWidget(self.status)

        note = QLabel(t("Le approvazioni ascoltano solo 127.0.0.1; "
                        "il token resta locale."))
        note.setProperty("muted", True)
        note.setWordWrap(True)
        root.addWidget(note)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self.hub.changed.connect(self._refresh)
        self._refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.list.scheduleDelayedItemsLayout()

    def _items(self) -> list[dict]:
        return [item for item in (getattr(self.hub, "approvals", None) or [])
                if isinstance(item, dict) and item.get("id") is not None]

    def _selected_id(self):
        entry = self.list.currentItem()
        return entry.data(Qt.ItemDataRole.UserRole) if entry is not None else None

    def _item_text(self, item: dict, now: float) -> str:
        waiting = max(0.0, now - _number(item.get("created"), now))
        left = max(0.0, _number(item.get("timeout_s"), 0.0) - waiting)
        source = _clean(item.get("source"), 40) or t("Agente")
        tool = _clean(item.get("tool"), 80)
        summary = _clean(item.get("summary"), 200)
        return (f"{source} \u00b7 {tool}\n{summary}\n"
                f"{int(waiting)}s {t('in attesa')} \u00b7 {int(left)}s {t('rimasti')}")

    def _details_text(self, item: dict | None) -> str:
        if item is None:
            return ""
        source = _clean(item.get("source"), 40) or t("Agente")
        tool = _clean(item.get("tool"), 80)
        lines = [f"{source} \u00b7 {tool}"]
        summary = str(item.get("summary") or "").strip()
        if summary:
            lines.append(_clean(summary, 200))
        cwd = str(item.get("cwd") or "").strip()
        if cwd:
            lines.append(f"cwd: {cwd}")
        details = str(item.get("details") or "").strip()
        if details:
            lines.append("")
            lines.append(details)
        return "\n".join(lines)

    def _update_details(self) -> None:
        items = self._items()
        current = self._selected_id()
        item = next((entry for entry in items if entry.get("id") == current), None)
        if item is None and items:
            item = items[0]
        text = self._details_text(item)
        if self.details.toPlainText() != text:
            self.details.setPlainText(text)

    def _on_selection(self) -> None:
        self._update_details()
        self._update_buttons()

    def _refresh(self) -> None:
        items = self._items()
        signature = tuple(item.get("id") for item in items)
        if signature != self._signature:
            self._signature = signature
            self.status.hide()
            current = self._selected_id()
            self.list.clear()
            now = time.time()
            for item in items:
                entry = QListWidgetItem(self._item_text(item, now))
                entry.setData(Qt.ItemDataRole.UserRole, item.get("id"))
                self.list.addItem(entry)
                if item.get("id") == current:
                    self.list.setCurrentItem(entry)
            if items and self.list.currentRow() < 0:
                self.list.setCurrentRow(0)
        else:
            self._tick()
        has_items = bool(items)
        self.list.setVisible(has_items)
        self.details.setVisible(has_items)
        self.empty.setVisible(not has_items)
        if not has_items:
            self.status.hide()
            error = getattr(self.hub, "approvals_error", None)
            if error:
                self.empty.setText(
                    f"{t('Approvazioni non disponibili')}\n"
                    f"{_unavailable_detail(error)}")
            else:
                self.empty.setText(t("Nessuna richiesta in attesa"))
        self._update_details()
        self._update_buttons()

    def _tick(self) -> None:
        """Countdown only: never rebuild here, so the list keeps its scroll."""
        items = self._items()
        now = time.time()
        bar = self.list.verticalScrollBar()
        position = bar.value()
        for index, item in enumerate(items):
            entry = self.list.item(index)
            if entry is None:
                continue
            text = self._item_text(item, now)
            if entry.text() != text:
                entry.setText(text)
        bar.setValue(position)

    def _update_buttons(self) -> None:
        selected = self._selected_id() is not None
        self.allow_button.setEnabled(selected)
        self.deny_button.setEnabled(selected)
        self.deny_all_button.setEnabled(bool(self._items()))

    def _resolve(self, allow: bool) -> bool:
        request_id = self._selected_id()
        if request_id is None:
            return False
        self.status.hide()
        ok = bool(self.hub.resolve_approval(request_id, allow))
        if not ok:
            self.status.setText(t("Richiesta scaduta o gi\u00e0 risolta."))
            self.status.show()
        self._refresh()
        return ok

    def _allow(self) -> None:
        self._resolve(True)

    def _deny(self) -> None:
        self._resolve(False)

    def _deny_all(self) -> None:
        self.status.hide()
        self.hub.deny_all_approvals()
        self._refresh()
