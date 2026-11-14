from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFontMetrics, QGuiApplication, QLinearGradient, QPainter,
                           QPen, QRadialGradient)
from PySide6.QtWidgets import QWidget

from .. import icons, theme

SIZE = 480
CENTER = 240.0
DISC_R = 220.0
RING_R = 145.0
HUB_R = 62.0
CHIP_W = 70.0
CHIP_H = 30.0
TAB_Y = 408.0


class ConvertWheel(QWidget):
    selected = Signal(str)
    closed = Signal()

    def __init__(self, path: str, groups, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMouseTracking(True)
        self.setFixedSize(SIZE, SIZE)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._path = path
        self._source_ext = Path(path).suffix.lstrip(".").upper() or "FILE"
        self._categories: list[tuple[str, list[dict]]] = []
        for title, items in groups:
            available = [item for item in items if item.get("available")]
            if available:
                self._categories.append((title, available))
        self._active = 0
        self._hover_chip = -1
        self._hover_tab = -1
        self._hover_close = False
        self._chip_rects: list[QRectF] = []
        self._tab_rects: list[QRectF] = []
        self._close_rect = QRectF()
        self._closed_emitted = False
        self._fonts = {}
        self._metrics = {}
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(160)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._build_geometry()

    # ------------------------------------------------------------------ setup
    def show_at(self, pos) -> None:
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = pos.x() - self.width() // 2
            y = pos.y() - self.height() // 2
            x = max(geo.left() + 8, min(x, geo.right() - self.width() - 8))
            y = max(geo.top() + 8, min(y, geo.bottom() - self.height() - 8))
            self.move(x, y)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.setFocus()
        self._fade.stop()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()

    def _items(self) -> list[dict]:
        if not self._categories:
            return []
        return self._categories[self._active][1]

    def _build_geometry(self) -> None:
        items = self._items()
        count = len(items)
        self._chip_rects = []
        for index in range(count):
            angle = math.radians(-90.0 + (360.0 / count) * index)
            cx = CENTER + math.cos(angle) * RING_R
            cy = CENTER + math.sin(angle) * RING_R
            self._chip_rects.append(
                QRectF(cx - CHIP_W / 2.0, cy - CHIP_H / 2.0, CHIP_W, CHIP_H)
            )

        self._tab_rects = []
        if len(self._categories) > 1:
            font = self._f(10, 500)
            metrics = self._fm(font)
            widths = [metrics.horizontalAdvance(title) + 24 for title, _ in self._categories]
            total = sum(widths) + 8 * (len(widths) - 1)
            x = CENTER - total / 2.0
            for width in widths:
                self._tab_rects.append(QRectF(x, TAB_Y, width, 24.0))
                x += width + 8.0

        self._close_rect = QRectF(CENTER + 28.0, CENTER - 50.0, 22.0, 22.0)

    # ------------------------------------------------------------------ paint
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        center = QPointF(CENTER, CENTER)

        p.setPen(Qt.PenStyle.NoPen)
        for i in range(18, 0, -1):
            grow = i * 1.2
            alpha = int(22.0 * (1.0 - i / 18.0) ** 2.2)
            if alpha <= 0:
                continue
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawEllipse(center, DISC_R + grow, DISC_R + grow)

        disc = QRadialGradient(center, DISC_R)
        disc.setColorAt(0.0, theme.BG_TOP)
        disc.setColorAt(0.58, theme.BG_MID)
        disc.setColorAt(1.0, theme.BG_BOTTOM)
        p.setBrush(disc)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.drawEllipse(center, DISC_R - 0.5, DISC_R - 0.5)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 8), 1.0))
        p.drawEllipse(center, RING_R, RING_R)

        hub = QRectF(CENTER - HUB_R, CENTER - HUB_R, HUB_R * 2.0, HUB_R * 2.0)
        hub_grad = QLinearGradient(hub.topLeft(), hub.bottomLeft())
        hub_grad.setColorAt(0.0, theme.BG_TOP)
        hub_grad.setColorAt(1.0, theme.BG_MID)
        p.setBrush(hub_grad)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.drawEllipse(hub)

        self._text(p, QRectF(hub.left(), CENTER - 26.0, hub.width(), 22.0),
                   self._source_ext, self._f(15, 600), theme.TEXT,
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        subtitle = "scegli formato" if self._categories else "nessun formato"
        self._text(p, QRectF(hub.left() + 8.0, CENTER + 6.0, hub.width() - 16.0, 16.0),
                   subtitle, self._f(10, 500), theme.TEXT3,
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

        close_color = theme.TEXT if self._hover_close else theme.TEXT3
        icons.close(p, self._close_rect.adjusted(5, 5, -5, -5), close_color, 1.3)

        for index, (title, _items) in enumerate(self._categories):
            if index >= len(self._tab_rects):
                break
            rect = self._tab_rects[index]
            active = index == self._active
            hover = index == self._hover_tab
            if active:
                p.setBrush(theme.alpha(theme.ACCENT, 34))
                p.setPen(QPen(theme.alpha(theme.ACCENT, 120), 1.0))
                color = theme.ACCENT
            else:
                p.setBrush(QColor(255, 255, 255, 9))
                p.setPen(QPen(theme.BORDER, 1.0))
                color = theme.TEXT2 if hover else theme.TEXT3
            p.drawRoundedRect(rect, 12.0, 12.0)
            self._text(p, rect, title, self._f(10, 500), color,
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

        items = self._items()
        for index, item in enumerate(items):
            if index >= len(self._chip_rects):
                break
            rect = self._chip_rects[index]
            hover = index == self._hover_chip
            if hover:
                p.setBrush(theme.alpha(theme.ACCENT, 34))
                p.setPen(QPen(theme.alpha(theme.ACCENT, 150), 1.0))
                color = theme.TEXT
            else:
                p.setBrush(QColor(255, 255, 255, 9))
                p.setPen(QPen(theme.BORDER, 1.0))
                color = theme.TEXT2
            p.drawRoundedRect(rect, 8.0, 8.0)
            self._text(p, rect, item.get("ext", "").upper(), self._f(10, 600), color,
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        p.end()

    # ---------------------------------------------------------------- events
    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        chip = next((i for i, r in enumerate(self._chip_rects) if r.contains(pos)), -1)
        tab = next((i for i, r in enumerate(self._tab_rects) if r.contains(pos)), -1)
        close = self._close_rect.contains(pos)
        if (chip, tab, close) != (self._hover_chip, self._hover_tab, self._hover_close):
            self._hover_chip = chip
            self._hover_tab = tab
            self._hover_close = close
            self.update()
        pointer = chip >= 0 or tab >= 0 or close
        self.setCursor(Qt.CursorShape.PointingHandCursor if pointer else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_chip = -1
        self._hover_tab = -1
        self._hover_close = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        if self._close_rect.contains(pos):
            self.close()
            return
        for index, rect in enumerate(self._tab_rects):
            if rect.contains(pos):
                self._active = index
                self._hover_tab = index
                self._build_geometry()
                self.update()
                return
        for index, rect in enumerate(self._chip_rects):
            if rect.contains(pos):
                items = self._items()
                if index < len(items):
                    self.selected.emit(items[index]["ext"])
                    self.close()
                return
        dx = pos.x() - CENTER
        dy = pos.y() - CENTER
        if dx * dx + dy * dy > DISC_R * DISC_R:
            self.close()

    def wheelEvent(self, event) -> None:
        if len(self._categories) > 1:
            delta = event.angleDelta().y()
            if delta:
                step = 1 if delta < 0 else -1
                self._active = (self._active + step) % len(self._categories)
                self._hover_chip = -1
                self._build_geometry()
                self.update()
                event.accept()
                return
        super().wheelEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event) -> None:
        if not self._closed_emitted:
            self._closed_emitted = True
            self.closed.emit()
        super().hideEvent(event)

    # --------------------------------------------------------------- helpers
    def _f(self, px: float, weight: int = 500):
        key = (px, weight)
        font = self._fonts.get(key)
        if font is None:
            font = theme.font(px, weight)
            self._fonts[key] = font
        return font

    def _fm(self, font) -> QFontMetrics:
        key = (font.pixelSize(), int(font.weight()))
        metrics = self._metrics.get(key)
        if metrics is None:
            metrics = QFontMetrics(font)
            self._metrics[key] = metrics
        return metrics

    def _text(self, p: QPainter, rect: QRectF, text: str, font, color: QColor,
              align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter) -> None:
        p.setFont(font)
        p.setPen(color)
        p.drawText(rect, int(align), text)
