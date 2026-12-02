"""Notification history dialog: recent Windows toasts, newest first."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QVBoxLayout, QWidget)

from ..i18n import t
from .clipboard import _relative
from .dialogs import Dialog


def _snippet(text, limit: int = 120) -> str:
    clean = " ".join(str(text or "").split())
    return clean[:limit]


def _at(item: dict) -> float:
    try:
        return float(item.get("at") or 0.0)
    except (TypeError, ValueError):
        return 0.0


class NotificationsDialog(Dialog):
    """Read-only view: opening an app and hiding rows locally are the only actions."""

    def __init__(self, hub, parent: QWidget | None = None):
        super().__init__(t("Notifiche"), parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.hub = hub
        hidden = getattr(hub, "notifications_hidden", None)
        if not isinstance(hidden, set):
            hidden = set()
            try:
                hub.notifications_hidden = hidden
            except Exception:
                pass
        self._hidden = hidden
        self._signature: tuple | None = None
        self.resize(560, 480)
        self.setMinimumSize(460, 360)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        self.list = QListWidget()
        self.list.setSpacing(2)
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.list.itemSelectionChanged.connect(self._update_buttons)
        self.list.itemDoubleClicked.connect(lambda _item: self._open_app())
        root.addWidget(self.list, 1)

        self.empty = QLabel(t("Nessuna notifica"))
        self.empty.setProperty("muted", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.hide()
        root.addWidget(self.empty, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self.open_button = QPushButton(t("Apri app"))
        self.open_button.clicked.connect(self._open_app)
        self.remove_button = QPushButton(t("Nascondi"))
        self.remove_button.clicked.connect(self._remove)
        self.clear_button = QPushButton(t("Nascondi tutte"))
        self.clear_button.clicked.connect(self._clear)
        for button in (self.open_button, self.remove_button, self.clear_button):
            footer.addWidget(button)
        root.addLayout(footer)

        self.open_hint = QLabel("")
        self.open_hint.setProperty("muted", True)
        self.open_hint.setWordWrap(True)
        root.addWidget(self.open_hint)

        note = QLabel(t("Le notifiche nascoste restano solo in questa vista; "
                        "la cronologia di Windows non viene modificata."))
        note.setProperty("muted", True)
        note.setWordWrap(True)
        root.addWidget(note)

        self.hub.changed.connect(self._refresh)
        self._refresh()

    # --------------------------------------------------------------- sources
    def _items(self) -> list[dict]:
        items = [item for item in (getattr(self.hub, "notifications", None) or [])
                 if isinstance(item, dict) and item.get("id") not in self._hidden]
        items.sort(key=_at, reverse=True)
        try:
            limit = max(1, int(self.hub.cfg.get("notification_rows", 30)))
        except (AttributeError, TypeError, ValueError):
            limit = 30
        return items[:limit]

    def _selected(self) -> dict | None:
        entry = self.list.currentItem()
        if entry is None:
            return None
        entry_id = entry.data(Qt.ItemDataRole.UserRole)
        return next((item for item in self._items() if item.get("id") == entry_id), None)

    # ---------------------------------------------------------------- render
    def _refresh(self) -> None:
        items = self._items()
        signature = tuple(
            (item.get("id"), item.get("at"), item.get("app"),
             item.get("title"), item.get("body"))
            for item in items
        )
        if signature == self._signature:
            self._update_buttons()
            return
        self._signature = signature
        current = self.list.currentItem()
        current_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        self.list.clear()
        for item in items:
            entry = QListWidgetItem()
            entry.setData(Qt.ItemDataRole.UserRole, item.get("id"))
            widget = self._row_widget(item)
            self.list.addItem(entry)
            self.list.setItemWidget(entry, widget)
            entry.setSizeHint(QSize(0, max(64, widget.sizeHint().height())))
            if item.get("id") == current_id:
                self.list.setCurrentItem(entry)
        if self.list.currentItem() is None and items:
            self.list.setCurrentRow(0)
        self.list.setVisible(bool(items))
        self.empty.setVisible(not items)
        self._update_buttons()

    @staticmethod
    def _row_widget(item: dict) -> QWidget:
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(8, 5, 8, 5)
        box.setSpacing(1)

        full_app = str(item.get("app") or "")
        full_title = str(item.get("title") or "")
        full_body = str(item.get("body") or "")

        top = QHBoxLayout()
        top.setSpacing(8)
        app = QLabel(_snippet(full_app, 80))
        app.setTextFormat(Qt.TextFormat.PlainText)
        app.setStyleSheet("font-weight: 600;")
        app.setToolTip(full_app)
        when = QLabel(_relative(item.get("at")))
        when.setProperty("muted", True)
        top.addWidget(app, 1)
        top.addWidget(when)
        box.addLayout(top)

        title = QLabel(_snippet(full_title, 160))
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setToolTip(full_title)
        body = QLabel(_snippet(full_body))
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setProperty("muted", True)
        body.setToolTip(full_body)
        box.addWidget(title)
        box.addWidget(body)
        return widget

    def _can_open(self, item: dict | None) -> bool:
        provider = getattr(self.hub, "notifications_provider", None)
        if item is None or provider is None:
            return False
        can_open = getattr(provider, "can_open", None)
        if callable(can_open):
            try:
                return bool(can_open(item))
            except Exception:
                return False
        return bool(item.get("aumid"))

    def _update_buttons(self) -> None:
        item = self._selected()
        can_open = self._can_open(item)
        self.open_button.setEnabled(can_open)
        self.remove_button.setEnabled(item is not None)
        self.clear_button.setEnabled(bool(self._items()))
        if item is None or can_open:
            self.open_hint.setText("")
        else:
            self.open_hint.setText(t("Impossibile aprire l'app per questa notifica."))

    # --------------------------------------------------------------- actions
    def _open_app(self) -> None:
        item = self._selected()
        opener = getattr(self.hub, "open_notification", None)
        if item is None or opener is None or not self._can_open(item):
            return
        opener(item)

    def _remove(self) -> None:
        item = self._selected()
        if item is None:
            return
        self._hidden.add(item.get("id"))
        self._refresh()

    def _clear(self) -> None:
        self._hidden.update(item.get("id") for item in self._items())
        self._refresh()
