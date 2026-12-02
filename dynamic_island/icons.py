from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer

ASSETS = Path(__file__).resolve().parent / "assets" / "kubai"
_KUBAI: dict[str, QPixmap | None] = {}


def kubai(name: str) -> QPixmap | None:
    """Static Kubai icon at 64 px, cached; draw it scaled down."""
    if name in _KUBAI:
        return _KUBAI[name]
    renderer = QSvgRenderer(str(ASSETS / f"{name}.svg"))
    if not renderer.isValid():
        _KUBAI[name] = None
        return None
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, 64, 64))
    painter.end()
    _KUBAI[name] = pixmap
    return pixmap



def _pen(color: QColor, width: float = 1.6) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def play(p: QPainter, r: QRectF, color: QColor) -> None:
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    cx, cy = r.center().x(), r.center().y()
    w = r.width() * 0.52
    h = r.height() * 0.62
    path = QPainterPath()
    path.moveTo(cx - w * 0.36, cy - h * 0.5)
    path.quadTo(cx - w * 0.1, cy - h * 0.35, cx + w * 0.5, cy - h * 0.05)
    path.quadTo(cx + w * 0.58, cy, cx + w * 0.5, cy + h * 0.05)
    path.quadTo(cx - w * 0.1, cy + h * 0.35, cx - w * 0.36, cy + h * 0.5)
    path.quadTo(cx - w * 0.46, cy, cx - w * 0.36, cy - h * 0.5)
    p.drawPath(path)
    p.restore()


def pause(p: QPainter, r: QRectF, color: QColor) -> None:
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    w = r.width() * 0.17
    h = r.height() * 0.58
    gap = r.width() * 0.14
    cx, cy = r.center().x(), r.center().y()
    p.drawRoundedRect(QRectF(cx - gap - w, cy - h / 2, w, h), w * 0.42, w * 0.42)
    p.drawRoundedRect(QRectF(cx + gap, cy - h / 2, w, h), w * 0.42, w * 0.42)
    p.restore()


def next_track(p: QPainter, r: QRectF, color: QColor) -> None:
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    cx, cy = r.center().x(), r.center().y()
    w = r.width() * 0.40
    h = r.height() * 0.52
    path = QPainterPath()
    path.moveTo(cx - w * 0.75, cy - h / 2)
    path.lineTo(cx + w * 0.22, cy)
    path.lineTo(cx - w * 0.75, cy + h / 2)
    path.closeSubpath()
    p.drawPath(path)
    bar_w = max(2.0, r.width() * 0.09)
    p.drawRoundedRect(QRectF(cx + w * 0.34, cy - h / 2, bar_w, h), bar_w / 2, bar_w / 2)
    p.restore()


def prev_track(p: QPainter, r: QRectF, color: QColor) -> None:
    p.save()
    p.translate(r.center())
    p.scale(-1, 1)
    p.translate(-r.center())
    next_track(p, r, color)
    p.restore()


def download(p: QPainter, r: QRectF, color: QColor, width: float = 1.6) -> None:
    p.save()
    p.setPen(_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    cx = r.center().x()
    top = r.top() + r.height() * 0.16
    bottom = r.top() + r.height() * 0.62
    p.drawLine(QPointF(cx, top), QPointF(cx, bottom))
    p.drawLine(QPointF(cx, bottom), QPointF(cx - r.width() * 0.20, bottom - r.height() * 0.18))
    p.drawLine(QPointF(cx, bottom), QPointF(cx + r.width() * 0.20, bottom - r.height() * 0.18))
    p.drawLine(QPointF(r.left() + r.width() * 0.18, r.top() + r.height() * 0.82),
               QPointF(r.right() - r.width() * 0.18, r.top() + r.height() * 0.82))
    p.restore()


def check(p: QPainter, r: QRectF, color: QColor, width: float = 1.8) -> None:
    p.save()
    p.setPen(_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(r.left() + r.width() * 0.22, r.center().y())
    path.lineTo(r.left() + r.width() * 0.43, r.top() + r.height() * 0.70)
    path.lineTo(r.left() + r.width() * 0.79, r.top() + r.height() * 0.31)
    p.drawPath(path)
    p.restore()


def prompt(p: QPainter, r: QRectF, color: QColor, width: float = 1.5) -> None:
    p.save()
    p.setPen(_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(r.left() + r.width() * 0.22, r.top() + r.height() * 0.28)
    path.lineTo(r.left() + r.width() * 0.43, r.top() + r.height() * 0.50)
    path.lineTo(r.left() + r.width() * 0.22, r.top() + r.height() * 0.72)
    p.drawPath(path)
    p.drawLine(QPointF(r.left() + r.width() * 0.54, r.top() + r.height() * 0.72),
               QPointF(r.left() + r.width() * 0.80, r.top() + r.height() * 0.72))
    p.restore()


def note(p: QPainter, r: QRectF, color: QColor) -> None:
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    stem_x = r.left() + r.width() * 0.62
    top = r.top() + r.height() * 0.20
    bottom = r.top() + r.height() * 0.74
    p.drawRoundedRect(QRectF(stem_x, top, max(1.5, r.width() * 0.09), bottom - top),
                      r.width() * 0.04, r.width() * 0.04)
    p.drawEllipse(QRectF(stem_x - r.width() * 0.26, bottom - r.height() * 0.10,
                         r.width() * 0.34, r.height() * 0.22))
    path = QPainterPath()
    path.moveTo(stem_x + r.width() * 0.08, top)
    path.quadTo(stem_x + r.width() * 0.34, top + r.height() * 0.04,
                stem_x + r.width() * 0.30, top + r.height() * 0.30)
    p.setPen(_pen(color, max(1.5, r.width() * 0.09)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.restore()


def chevron_down(p: QPainter, r: QRectF, color: QColor, width: float = 1.5) -> None:
    p.save()
    p.setPen(_pen(color, width))
    path = QPainterPath()
    path.moveTo(r.left() + r.width() * 0.2, r.top() + r.height() * 0.38)
    path.lineTo(r.center().x(), r.top() + r.height() * 0.62)
    path.lineTo(r.right() - r.width() * 0.2, r.top() + r.height() * 0.38)
    p.drawPath(path)
    p.restore()


def dot(p: QPainter, r: QRectF, color: QColor) -> None:
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawEllipse(r)
    p.restore()


def spinner_arc(p: QPainter, r: QRectF, color: QColor, angle_deg: float, span_deg: float = 90.0,
                width: float = 2.0) -> None:
    p.save()
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(r, int(angle_deg * 16), int(span_deg * 16))
    p.restore()


def triangle_wave(p: QPainter, rect: QRectF, color: QColor, phase: float, bars: int = 5,
                  active: bool = True) -> None:
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    gap = rect.width() / (bars * 2.0 - 0.4)
    bw = gap * 0.95
    mid = rect.center().y()
    max_h = rect.height()
    for i in range(bars):
        if active:
            h = max_h * (0.28 + 0.72 * (0.5 + 0.5 * math.sin(phase * 3.1 + i * 1.7)))
        else:
            h = max_h * (0.22 + 0.10 * (i % 2))
        h = max(2.0, h)
        x = rect.left() + i * (bw + gap * 0.9)
        p.drawRoundedRect(QRectF(x, mid - h / 2, bw, h), bw / 2, bw / 2)
    p.restore()


def file_icon(p: QPainter, r: QRectF, color: QColor, width: float = 1.5) -> None:
    p.save()
    p.setPen(_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    left = r.left() + r.width() * 0.24
    right = r.right() - r.width() * 0.24
    top = r.top() + r.height() * 0.12
    bottom = r.bottom() - r.height() * 0.12
    fold = r.width() * 0.24
    path = QPainterPath()
    path.moveTo(left, top)
    path.lineTo(right - fold, top)
    path.lineTo(right, top + fold)
    path.lineTo(right, bottom)
    path.lineTo(left, bottom)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(right - fold, top), QPointF(right - fold, top + fold))
    p.drawLine(QPointF(right - fold, top + fold), QPointF(right, top + fold))
    p.restore()


def folder_icon(p: QPainter, r: QRectF, color: QColor, width: float = 1.5) -> None:
    p.save()
    p.setPen(_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    left = r.left() + r.width() * 0.18
    right = r.right() - r.width() * 0.18
    top = r.top() + r.height() * 0.22
    bottom = r.bottom() - r.height() * 0.16
    path = QPainterPath()
    path.moveTo(left, top + r.height() * 0.10)
    path.lineTo(left + r.width() * 0.36, top + r.height() * 0.10)
    path.lineTo(left + r.width() * 0.46, top + r.height() * 0.26)
    path.lineTo(right, top + r.height() * 0.26)
    path.lineTo(right, bottom)
    path.lineTo(left, bottom)
    path.closeSubpath()
    p.drawPath(path)
    p.restore()


def plus(p: QPainter, r: QRectF, color: QColor, width: float = 1.5) -> None:
    p.save()
    p.setPen(_pen(color, width))
    cx, cy = r.center().x(), r.center().y()
    p.drawLine(QPointF(cx, r.top() + r.height() * 0.18), QPointF(cx, r.bottom() - r.height() * 0.18))
    p.drawLine(QPointF(r.left() + r.width() * 0.18, cy), QPointF(r.right() - r.width() * 0.18, cy))
    p.restore()


def close(p: QPainter, r: QRectF, color: QColor, width: float = 1.5) -> None:
    p.save()
    p.setPen(_pen(color, width))
    a = r.adjusted(r.width() * 0.28, r.height() * 0.28, -r.width() * 0.28, -r.height() * 0.28)
    p.drawLine(a.topLeft(), a.bottomRight())
    p.drawLine(a.topRight(), a.bottomLeft())
    p.restore()


def bluetooth(p: QPainter, r: QRectF, color: QColor, width: float = 1.5) -> None:
    p.save()
    p.setPen(_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    cx = r.center().x()
    top = r.top() + r.height() * 0.10
    bottom = r.bottom() - r.height() * 0.10
    left = r.left() + r.width() * 0.24
    right = r.right() - r.width() * 0.24
    p.drawLine(QPointF(cx, top), QPointF(cx, bottom))
    path = QPainterPath()
    path.moveTo(cx, top)
    path.lineTo(right, r.top() + r.height() * 0.30)
    path.lineTo(left, r.top() + r.height() * 0.70)
    path.lineTo(cx, bottom)
    p.drawPath(path)
    p.restore()


def convert(p: QPainter, r: QRectF, color: QColor, width: float = 1.4) -> None:
    p.save()
    p.setPen(_pen(color, width))
    x1 = r.left() + r.width() * 0.20
    x2 = r.right() - r.width() * 0.20
    y1 = r.top() + r.height() * 0.36
    y2 = r.top() + r.height() * 0.64
    p.drawLine(QPointF(x1, y1), QPointF(x2, y1))
    p.drawLine(QPointF(x2, y1), QPointF(x2 - r.width() * 0.15, y1 - r.height() * 0.13))
    p.drawLine(QPointF(x2, y1), QPointF(x2 - r.width() * 0.15, y1 + r.height() * 0.13))
    p.drawLine(QPointF(x2, y2), QPointF(x1, y2))
    p.drawLine(QPointF(x1, y2), QPointF(x1 + r.width() * 0.15, y2 - r.height() * 0.13))
    p.drawLine(QPointF(x1, y2), QPointF(x1 + r.width() * 0.15, y2 + r.height() * 0.13))
    p.restore()


def moon(p: QPainter, r: QRectF, color: QColor, width: float = 1.5) -> None:
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    outer = QPainterPath()
    outer.addEllipse(r)
    inner = QPainterPath()
    inner.addEllipse(r.translated(r.width() * 0.32, -r.height() * 0.12))
    p.drawPath(outer.subtracted(inner))
    p.restore()


def volume(p: QPainter, r: QRectF, color: QColor, width: float = 1.5,
           muted: bool = False) -> None:
    p.save()
    x, y, w, h = r.left(), r.top(), r.width(), r.height()
    path = QPainterPath()
    path.moveTo(x + w * 0.12, y + h * 0.40)
    path.lineTo(x + w * 0.30, y + h * 0.40)
    path.lineTo(x + w * 0.52, y + h * 0.20)
    path.lineTo(x + w * 0.52, y + h * 0.80)
    path.lineTo(x + w * 0.30, y + h * 0.60)
    path.lineTo(x + w * 0.12, y + h * 0.60)
    path.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPath(path)
    if muted:
        p.setPen(_pen(color, max(1.5, width)))
        p.drawLine(QPointF(x + w * 0.18, y + h * 0.18),
                   QPointF(x + w * 0.82, y + h * 0.82))
    else:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(color, width))
        p.drawArc(QRectF(x + w * 0.44, y + h * 0.36, w * 0.20, h * 0.28),
                  -50 * 16, 100 * 16)
        p.drawArc(QRectF(x + w * 0.46, y + h * 0.24, w * 0.32, h * 0.52),
                  -50 * 16, 100 * 16)
    p.restore()


def bell(p: QPainter, r: QRectF, color: QColor, width: float = 1.5) -> None:
    p.save()
    p.setPen(_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    x, y, w, h = r.left(), r.top(), r.width(), r.height()
    left, right = x + w * 0.24, x + w * 0.76
    bottom = y + h * 0.74
    path = QPainterPath()
    path.moveTo(left, bottom)
    path.quadTo(left + w * 0.02, y + h * 0.40, x + w * 0.50, y + h * 0.18)
    path.quadTo(right - w * 0.02, y + h * 0.40, right, bottom)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(left - w * 0.06, bottom),
               QPointF(right + w * 0.06, bottom))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawEllipse(QPointF(x + w * 0.50, y + h * 0.84), w * 0.07, h * 0.06)
    p.restore()
