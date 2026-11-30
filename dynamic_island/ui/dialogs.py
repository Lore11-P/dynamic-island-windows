"""Shared look for the app's dialogs, built from the active theme."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog, QWidget

from .. import theme


def _css(color: QColor) -> str:
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {color.alpha()})"


def _solid(color: QColor) -> QColor:
    """Composite a translucent theme colour over near-black for opaque windows."""
    if color.alpha() >= 255:
        return QColor(color)
    under = QColor(8, 8, 10)
    a = color.alphaF()
    return QColor(
        int(round(color.red() * a + under.red() * (1.0 - a))),
        int(round(color.green() * a + under.green() * (1.0 - a))),
        int(round(color.blue() * a + under.blue() * (1.0 - a))),
    )


def _stylesheet() -> str:
    surface = _css(_solid(theme.BG_MID))
    text = _css(theme.TEXT)
    text2 = _css(theme.TEXT2)
    text3 = _css(theme.TEXT3)
    accent = _css(theme.ACCENT)
    accent_soft = _css(theme.alpha(theme.ACCENT, 55))
    field = _css(theme.alpha(theme.TEXT, 14))
    field_hover = _css(theme.alpha(theme.TEXT, 24))
    field_press = _css(theme.alpha(theme.TEXT, 34))
    line = _css(theme.alpha(theme.TEXT, 34))
    line_soft = _css(theme.BORDER)

    return f"""
QDialog {{
    background-color: {surface};
    color: {text};
}}
QLabel {{
    color: {text};
    background: transparent;
}}
QLabel[muted="true"] {{
    color: {text2};
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {field};
    border: 1px solid {line};
    border-radius: 6px;
    color: {text};
    padding: 4px 8px;
    min-height: 22px;
    selection-background-color: {accent};
    selection-color: {surface};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {accent};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {text3};
}}
QLineEdit[path="true"] {{
    font-family: Consolas, "Courier New", monospace;
    font-size: 11px;
}}
QComboBox QAbstractItemView {{
    background-color: {surface};
    border: 1px solid {line};
    color: {text};
    selection-background-color: {accent_soft};
    selection-color: {text};
    outline: none;
}}
QCheckBox {{
    color: {text};
    background: transparent;
    spacing: 8px;
}}
QCheckBox:disabled {{
    color: {text3};
}}
QPushButton {{
    background-color: {field};
    border: 1px solid {line};
    border-radius: 6px;
    color: {text};
    padding: 5px 16px;
    min-width: 64px;
}}
QPushButton:hover {{
    background-color: {field_hover};
}}
QPushButton:pressed {{
    background-color: {field_press};
}}
QPushButton:disabled {{
    color: {text3};
}}
QPushButton:default {{
    border-color: {accent};
}}
QListWidget {{
    background-color: {field};
    border: 1px solid {line};
    border-radius: 6px;
    color: {text};
    outline: none;
}}
QListWidget::item {{
    padding: 4px 6px;
    border-radius: 4px;
}}
QListWidget::item:hover {{
    background-color: {field_hover};
}}
QListWidget::item:selected {{
    background-color: {accent_soft};
    color: {text};
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QGroupBox {{
    border: 1px solid {line_soft};
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 6px;
    color: {text2};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: {text2};
}}
QToolTip {{
    background-color: {surface};
    border: 1px solid {line};
    color: {text};
    padding: 4px;
}}
"""


def style_dialog(widget: QWidget) -> None:
    widget.setStyleSheet(_stylesheet())


class Dialog(QDialog):
    """QDialog with the standard title, styling, minimum width and Esc-to-close."""

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setModal(True)
        self.setMinimumWidth(420)
        style_dialog(self)
