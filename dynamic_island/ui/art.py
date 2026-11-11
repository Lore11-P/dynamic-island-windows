from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap

from .. import icons, theme

SIZE = 256


class ArtCache:
    def __init__(self):
        self._cache: dict[str, tuple[QPixmap, QColor]] = {}

    def get(self, path: str | None, key: str) -> tuple[QPixmap, QColor]:
        cache_key = path if path else "ph:" + key
        hit = self._cache.get(cache_key)
        if hit is not None:
            return hit

        pixmap = QPixmap()
        accent = QColor(theme.ACCENT)
        if path:
            img = QImage(path)
            if not img.isNull():
                accent = _dominant(img)
                pixmap = _square_pixmap(img)
        if pixmap.isNull():
            pixmap, accent = _placeholder(key)
        self._cache[cache_key] = (pixmap, accent)
        return pixmap, accent


def _square_pixmap(img: QImage) -> QPixmap:
    side = min(img.width(), img.height())
    img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
    img = img.scaled(SIZE, SIZE, Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
    return QPixmap.fromImage(img)


def _dominant(img: QImage) -> QColor:
    small = img.scaled(24, 24, Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
    small = small.convertToFormat(QImage.Format.Format_RGB32)
    best: list[tuple[float, QColor]] = []
    for y in range(small.height()):
        for x in range(small.width()):
            c = QColor(small.pixel(x, y))
            h, s, v, _ = c.getHsvF()
            if h < 0:
                continue
            if s < 0.18 or v < 0.15:
                continue
            best.append((s * v, c))
    if not best:
        return QColor(theme.ACCENT)
    best.sort(key=lambda t: t[0], reverse=True)
    take = best[: max(1, len(best) // 5)]
    r = sum(c.red() for _, c in take) / len(take)
    g = sum(c.green() for _, c in take) / len(take)
    b = sum(c.blue() for _, c in take) / len(take)
    return theme.readable_accent(QColor(int(r), int(g), int(b)))


def _placeholder(key: str) -> tuple[QPixmap, QColor]:
    img = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(26, 26, 29))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor(255, 255, 255, 18), 2.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(1, 1, SIZE - 2, SIZE - 2))
    icons.note(p, QRectF(SIZE * 0.36, SIZE * 0.30, SIZE * 0.28, SIZE * 0.40),
               QColor(255, 255, 255, 54))
    p.end()
    return QPixmap.fromImage(img), QColor(theme.ACCENT)
