"""Clipboard history dialog: search, preview, pin and delete."""
from __future__ import annotations

import datetime
import os
import time

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QStyle, QVBoxLayout,
                               QWidget)

from .. import theme
from ..i18n import t
from .dialogs import Dialog


def _relative(at) -> str:
    try:
        stamp = float(at)
    except (TypeError, ValueError):
        return ""
    if stamp <= 0:
        return ""
    diff = max(0.0, time.time() - stamp)
    if diff < 60:
        return t("ora")
    if diff < 3600:
        return f"{int(diff // 60)} min"
    today = datetime.date.today()
    try:
        day = datetime.datetime.fromtimestamp(stamp).date()
    except (OverflowError, OSError, ValueError):
        return ""
    if day == today:
        return f"{int(diff // 3600)} h"
    if day == today - datetime.timedelta(days=1):
        return t("ieri")
    return day.strftime("%d/%m")


def _preview(entry: dict) -> str:
    kind = entry.get("kind")
    if kind == "image":
        return t("Immagine")
    if kind == "files":
        files = entry.get("files") or []
        if not files:
            return t("File")
        name = os.path.basename(str(files[0]))
        return f"{name} (+{len(files) - 1})" if len(files) > 1 else name
    for line in str(entry.get("text") or "").splitlines():
        clean = " ".join(line.split())
        if clean:
            return clean
    return ""


class _List(QListWidget):
    activated_by_key = Signal()
    delete_pressed = Signal()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.activated_by_key.emit()
            return
        if event.key() == Qt.Key.Key_Delete:
            self.delete_pressed.emit()
            return
        super().keyPressEvent(event)


class ClipboardDialog(Dialog):
    """Modal history view; double click or Enter copies and closes."""

    def __init__(self, hub, parent: QWidget | None = None):
        super().__init__(t("Appunti"), parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.hub = hub
        self.resize(560, 460)
        self.setMinimumSize(460, 360)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        self.search = QLineEdit()
        self.search.setPlaceholderText(t("Cerca negli appunti"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._refresh)
        self.search.returnPressed.connect(self._copy_selected)
        root.addWidget(self.search)

        self.list = _List()
        self.list.setIconSize(QSize(40, 40))
        self.list.setSpacing(2)
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.list.itemDoubleClicked.connect(lambda _item: self._copy_selected())
        self.list.activated_by_key.connect(self._copy_selected)
        self.list.delete_pressed.connect(self._remove_selected)
        self.list.itemSelectionChanged.connect(self._update_buttons)
        root.addWidget(self.list, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self.copy_button = QPushButton(t("Copia"))
        self.copy_button.setDefault(True)
        self.copy_button.clicked.connect(self._copy_selected)
        self.pin_button = QPushButton(t("Fissa"))
        self.pin_button.clicked.connect(self._toggle_pin)
        self.delete_button = QPushButton(t("Elimina"))
        self.delete_button.clicked.connect(self._remove_selected)
        self.clear_button = QPushButton(t("Svuota non fissati"))
        self.clear_button.clicked.connect(self._clear)
        for button in (self.copy_button, self.pin_button,
                       self.delete_button, self.clear_button):
            footer.addWidget(button)
        root.addLayout(footer)

        disclosure = QLabel(t("La cronologia resta su questo PC e non è cifrata; "
                              "i gestori di password sono esclusi."))
        disclosure.setProperty("muted", True)
        disclosure.setWordWrap(True)
        root.addWidget(disclosure)

        find = QShortcut(QKeySequence.StandardKey.Find, self)
        find.activated.connect(self._focus_search)

        provider = self._provider()
        if provider is not None:
            provider.updated.connect(self._refresh)
        self._refresh()

    def _provider(self):
        return getattr(self.hub, "clipboard_provider", None)

    def _focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def _selected(self) -> dict | None:
        item = self.list.currentItem()
        if item is None:
            return None
        entry_id = item.data(Qt.ItemDataRole.UserRole)
        if not entry_id:
            return None
        return next((e for e in self._all_entries() if e.get("id") == entry_id), None)

    def _all_entries(self) -> list[dict]:
        provider = self._provider()
        if provider is not None:
            return provider.items()
        return list(getattr(self.hub, "clipboard", []) or [])

    def _refresh(self) -> None:
        provider = self._provider()
        query = self.search.text()
        if provider is not None:
            entries = provider.search(query)
        else:
            entries = []
        previous = self.list.currentItem()
        previous_id = previous.data(Qt.ItemDataRole.UserRole) if previous else None

        self.list.clear()
        if not entries:
            if provider is None:
                message = t("Appunti non disponibili")
            elif not self._all_entries():
                message = t("Nessun appunto")
            else:
                message = t("Nessun risultato")
            item = QListWidgetItem(message)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setForeground(theme.TEXT3)
            self.list.addItem(item)
        else:
            for entry in entries:
                item = QListWidgetItem(self._label(entry))
                item.setData(Qt.ItemDataRole.UserRole, entry.get("id"))
                item.setIcon(self._icon(entry))
                item.setSizeHint(QSize(0, 50))
                self.list.addItem(item)
                if entry.get("id") == previous_id:
                    self.list.setCurrentItem(item)
        if self.list.currentItem() is None and entries:
            self.list.setCurrentRow(0)
        self._update_buttons()

    @staticmethod
    def _label(entry: dict) -> str:
        prefix = "\U0001F4CC " if entry.get("pinned") else ""
        relative = _relative(entry.get("at"))
        suffix = f"  \u00b7  {relative}" if relative else ""
        return f"{prefix}{_preview(entry)}{suffix}"

    def _icon(self, entry: dict) -> QIcon:
        if entry.get("kind") == "image":
            reader = QImageReader(str(entry.get("path") or ""))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read()
            if not image.isNull():
                return QIcon(QPixmap.fromImage(image))
        elif entry.get("kind") == "files":
            return self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon)
        return QIcon()

    def _update_buttons(self) -> None:
        entry = self._selected()
        enabled = entry is not None and self._provider() is not None
        self.copy_button.setEnabled(enabled)
        self.pin_button.setEnabled(enabled)
        self.delete_button.setEnabled(enabled)
        self.pin_button.setText(t("Non fissare") if entry and entry.get("pinned")
                                else t("Fissa"))
        self.clear_button.setEnabled(bool(self._all_entries())
                                     and self._provider() is not None)

    def _copy_selected(self) -> None:
        entry = self._selected()
        provider = self._provider()
        if entry is None or provider is None:
            return
        if self.hub.copy_clipboard(entry.get("id")):
            self.accept()

    def _toggle_pin(self) -> None:
        entry = self._selected()
        if entry is not None:
            self.hub.toggle_clipboard_pin(entry.get("id"))

    def _remove_selected(self) -> None:
        entry = self._selected()
        if entry is not None:
            self.hub.remove_clipboard(entry.get("id"))

    def _clear(self) -> None:
        self.hub.clear_clipboard(True)
