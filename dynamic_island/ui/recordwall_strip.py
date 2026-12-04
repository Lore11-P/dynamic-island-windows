"""Compact record wall strip: focus sleeve, album rack, queue and transport.

A pure view over a hidden RecordWallDialog controller. It reads the controller
state on every repaint and forwards clicks; it never owns a provider or player.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import QWidget

from .. import theme
from ..i18n import t

STRIP_H = 174
MIN_W = 900
PANEL_RADIUS = 16.0
LEFT_W = 230.0
RIGHT_W = 270.0
COLUMN_GAP = 18.0
COVER = 52.0
COVER_GAP = 8.0
FOCUS_COVER = 86.0
CHIP_H = 28.0
CHIP_GAP = 6.0
MAX_CHIPS = 6
BUTTON = 36.0
BUTTON_GAP = 18.0


def _font(px: int, weight: QFont.Weight = QFont.Weight.Normal,
          spacing: float = 0.0) -> QFont:
    font = QFont()
    font.setPixelSize(px)
    font.setWeight(weight)
    if spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return font


def _album_color(album) -> QColor:
    key = str(getattr(album, "id", "") or getattr(album, "title", ""))
    hue = sum(key.encode("utf-8", "replace")) % 360
    return QColor.fromHsl(hue, 110, 120)


class RecordWallStrip(QWidget):
    """Read-only landscape strip driven by a RecordWallDialog controller."""

    configure_requested = Signal()

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(parent)
        self._controller = controller
        self.setFixedHeight(STRIP_H)
        self.setMinimumWidth(MIN_W)
        self.setMouseTracking(True)

        self._scroll = 0.0
        self._hover: tuple[str, object] | None = None
        self._hits: list[tuple[QRectF, str, object]] = []
        self._covers_row = QRectF()

        changed = getattr(controller, "changed", None)
        if changed is not None:
            changed.connect(self.update)

    # ------------------------------------------------------------ paint
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, PANEL_RADIUS, PANEL_RADIUS)
        painter.fillPath(path, theme.BG_TOP)
        painter.setPen(QPen(theme.BORDER, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        view = getattr(self._controller, "view", None)
        albums = list(getattr(self._controller, "_albums", None) or [])
        covers = getattr(view, "_covers", None) if view is not None else None
        if not isinstance(covers, dict):
            covers = {}
        focus = getattr(view, "_focus", None) if view is not None else None
        queue = list(getattr(view, "_queue", None) or []) if view is not None else []
        try:
            index = int(getattr(view, "_index", 0) or 0)
        except (TypeError, ValueError):
            index = 0
        playing = bool(getattr(view, "_playing", False)) if view is not None else False
        source = str(getattr(self._controller, "_source", "")
                     or getattr(view, "_source", "") or "navidrome")

        self._hits = []
        inner = rect.adjusted(14, 10, -14, -10)
        left_w = min(LEFT_W, inner.width() * 0.34)
        right_w = min(RIGHT_W, inner.width() * 0.40)
        left = QRectF(inner.left(), inner.top(), left_w, inner.height())
        right = QRectF(inner.right() - right_w, inner.top(),
                       right_w, inner.height())
        center = QRectF(left.right() + COLUMN_GAP, inner.top(),
                        max(1.0, right.left() - COLUMN_GAP
                            - (left.right() + COLUMN_GAP)),
                        inner.height())

        self._paint_left(painter, left, focus, covers, source)
        self._paint_rack(painter, QRectF(center.left(), center.top() + 30.0,
                                         center.width(), COVER),
                         albums, covers, focus)
        self._paint_chips(painter,
                          QRectF(center.left(), center.top() + 96.0,
                                 center.width(), CHIP_H),
                          queue, index, bool(albums))
        self._paint_right(painter, right, queue, index, focus, playing)
        painter.end()

    def _paint_left(self, painter: QPainter, rect: QRectF, album,
                    covers: dict, source: str) -> None:
        cover = QRectF(rect.left(), rect.top() + 4.0, FOCUS_COVER, FOCUS_COVER)
        self._paint_art(painter, cover, album, covers, radius=9.0)

        title = str(getattr(album, "title", "") or t("Record Wall"))
        artist = str(getattr(album, "artist", "") or t("Scegli un disco"))
        top = cover.bottom() + 9.0
        self._draw(painter, QRectF(rect.left(), top, rect.width(), 18.0),
                   title, _font(13, QFont.Weight.DemiBold), theme.TEXT)
        self._draw(painter, QRectF(rect.left(), top + 18.0,
                                   rect.width(), 14.0),
                   artist, _font(11), theme.TEXT3)

        label = "SPOTIFY" if source == "spotify" else "SONORA"
        badge_font = _font(8, QFont.Weight.DemiBold, 1.2)
        badge_w = min(rect.width(),
                      QFontMetricsF(badge_font).horizontalAdvance(label) + 16.0)
        badge = QRectF(rect.left(), rect.bottom() - 16.0, badge_w, 16.0)
        spotify = source == "spotify"
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.alpha(theme.ACCENT, 34) if spotify
                         else theme.alpha(theme.TEXT, 12))
        painter.drawRoundedRect(badge, 8.0, 8.0)
        self._draw(painter, badge, label, badge_font,
                   theme.ACCENT if spotify else theme.TEXT3,
                   Qt.AlignmentFlag.AlignCenter)
        self._hits.append((badge, "source", None))
        config = QRectF(badge.right() + 8.0, badge.top(), 52.0, badge.height())
        self._draw(painter, config, "Config", _font(9, QFont.Weight.DemiBold),
                   theme.TEXT3)
        self._hits.append((config, "config", None))

    def _paint_rack(self, painter: QPainter, rect: QRectF, albums: list,
                    covers: dict, focus) -> None:
        self._covers_row = rect
        step = COVER + COVER_GAP
        content = len(albums) * step - COVER_GAP
        maximum = max(0.0, content - rect.width())
        self._scroll = max(0.0, min(self._scroll, maximum))

        if not albums:
            self._draw(painter, rect, t("Nessun album"),
                       _font(10), theme.TEXT3, Qt.AlignmentFlag.AlignCenter)
            return

        focus_id = str(getattr(focus, "id", "")) if focus is not None else None
        painter.save()
        painter.setClipRect(rect.adjusted(-3, -3, 3, 3))
        start = rect.left() - self._scroll
        for i, album in enumerate(albums):
            left = start + i * step
            if left + COVER < rect.left() - 8.0 or left > rect.right() + 8.0:
                continue
            cover = QRectF(left, rect.top(), COVER, COVER)
            self._paint_art(painter, cover, album, covers, radius=6.0)

            album_id = str(getattr(album, "id", ""))
            focused = focus_id is not None and album_id == focus_id
            hovered = self._hover == ("cover", album_id)
            if focused or hovered:
                painter.setPen(QPen(theme.ACCENT if focused
                                    else theme.alpha(theme.TEXT, 150),
                                    2.0 if focused else 1.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(cover.adjusted(-1.5, -1.5, 1.5, 1.5),
                                        7.0, 7.0)
            self._hits.append((cover, "cover", album))
        painter.restore()

    def _paint_chips(self, painter: QPainter, rect: QRectF, queue: list,
                     index: int, has_albums: bool) -> None:
        if not queue:
            if has_albums:
                self._draw(painter, rect, t("Scegli un disco"),
                           _font(10), theme.TEXT3,
                           Qt.AlignmentFlag.AlignCenter)
            return

        index = max(0, min(index, len(queue) - 1))
        count = min(MAX_CHIPS, len(queue))
        start = max(0, min(index - 2, len(queue) - count))
        width = min(170.0, (rect.width() - CHIP_GAP * (count - 1)) / count)
        total = count * width + CHIP_GAP * (count - 1)
        x = rect.left() + max(0.0, (rect.width() - total) / 2.0)

        for slot in range(count):
            i = start + slot
            track = queue[i]
            chip = QRectF(x, rect.top(), width, rect.height())
            x += width + CHIP_GAP
            current = i == index
            hovered = self._hover == ("chip", i)

            painter.setPen(QPen(theme.alpha(theme.ACCENT, 150), 1.0)
                           if current else Qt.PenStyle.NoPen)
            painter.setBrush(theme.alpha(theme.ACCENT, 34) if current
                             else theme.alpha(theme.TEXT, 14 if hovered else 7))
            painter.drawRoundedRect(chip, 8.0, 8.0)

            number_font = _font(9, QFont.Weight.Medium, 0.4)
            painter.setFont(number_font)
            painter.setPen(theme.ACCENT if current else theme.TEXT3)
            painter.drawText(
                QRectF(chip.left() + 7.0, chip.top(), 22.0, chip.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{i + 1:02d}")

            remaining = max(0.0, chip.width() - 33.0)
            self._draw(
                painter,
                QRectF(chip.left() + 29.0, chip.top(), remaining,
                       chip.height()),
                str(getattr(track, "title", "") or ""),
                _font(10, QFont.Weight.DemiBold if current
                      else QFont.Weight.Normal),
                theme.TEXT if current else theme.TEXT2)
            self._hits.append((chip, "chip", i))

    def _paint_right(self, painter: QPainter, rect: QRectF, queue: list,
                     index: int, focus, playing: bool) -> None:
        group_h = BUTTON + 16.0 + 18.0 + 15.0
        top = rect.top() + max(0.0, (rect.height() - group_h) / 2.0)
        total = BUTTON * 3 + BUTTON_GAP * 2
        x = rect.center().x() - total / 2.0
        media_icon = getattr(self._controller, "_media_icon", None)

        for key in ("prev", "play", "next"):
            button = QRectF(x, top, BUTTON, BUTTON)
            x += BUTTON + BUTTON_GAP
            hovered = self._hover == ("control", key)
            if key == "play":
                fill = theme.alpha(theme.ACCENT, 36 if hovered else 22)
                border = theme.alpha(theme.ACCENT, 220 if hovered else 150)
            else:
                fill = theme.alpha(theme.TEXT, 24 if hovered else 10)
                border = theme.alpha(theme.TEXT, 90 if hovered else 30)
            painter.setPen(QPen(border, 1.0))
            painter.setBrush(fill)
            painter.drawEllipse(button)

            if callable(media_icon):
                kind = ("pause" if playing else "play") if key == "play" else key
                icon = media_icon(kind)
                if icon is not None and not icon.isNull():
                    icon.paint(painter, button.toRect(),
                               Qt.AlignmentFlag.AlignCenter)
            self._hits.append((button, "control", key))

        if queue:
            track = queue[max(0, min(index, len(queue) - 1))]
            title = str(getattr(track, "title", "") or "")
            artist = str(getattr(track, "artist", "") or "")
        elif focus is not None:
            title = str(getattr(focus, "title", "") or "")
            artist = str(getattr(focus, "artist", "") or "")
        else:
            title, artist = t("Record Wall"), t("Scegli un disco")

        text_top = top + BUTTON + 16.0
        self._draw(painter, QRectF(rect.left(), text_top, rect.width(), 18.0),
                   title, _font(13, QFont.Weight.DemiBold), theme.TEXT,
                   Qt.AlignmentFlag.AlignCenter)
        self._draw(painter, QRectF(rect.left(), text_top + 18.0,
                                   rect.width(), 15.0),
                   artist, _font(11), theme.TEXT3,
                   Qt.AlignmentFlag.AlignCenter)

    # ----------------------------------------------------------- pieces
    def _paint_art(self, painter: QPainter, rect: QRectF, album,
                   covers: dict, radius: float) -> None:
        pixmap = (covers.get(getattr(album, "cover_art", ""))
                  if album is not None else None)
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            crop = self._crop(pixmap, rect.width())
            if not crop.isNull():
                painter.save()
                path = QPainterPath()
                path.addRoundedRect(rect, radius, radius)
                painter.setClipPath(path)
                painter.drawPixmap(rect.toRect(), crop)
                painter.restore()
                return

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_album_color(album) if album is not None
                         else theme.alpha(theme.TEXT, 8))
        painter.drawRoundedRect(rect, radius, radius)
        label = (str(getattr(album, "title", "") or "?").strip()[:1].upper()
                 if album is not None else "\u266a")
        painter.setPen(theme.alpha(QColor(255, 255, 255), 205))
        painter.setFont(_font(max(9, int(rect.width() * 0.30)),
                              QFont.Weight.Bold))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label or "\u266a")

    def _crop(self, pixmap: QPixmap, size: float) -> QPixmap:
        ratio = self.devicePixelRatioF() or 1.0
        target = max(1, int(round(size * ratio)))
        scaled = pixmap.scaled(
            target, target, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation)
        x = max(0, (scaled.width() - target) // 2)
        y = max(0, (scaled.height() - target) // 2)
        return scaled.copy(x, y, target, target)

    def _draw(self, painter: QPainter, rect: QRectF, text: str, font: QFont,
              color: QColor,
              align=Qt.AlignmentFlag.AlignLeft
              | Qt.AlignmentFlag.AlignVCenter) -> None:
        painter.setFont(font)
        painter.setPen(color)
        label = QFontMetricsF(font).elidedText(
            str(text), Qt.TextElideMode.ElideRight, max(0.0, rect.width()))
        painter.drawText(rect, align, label)

    # ----------------------------------------------------------- mouse
    def _hit_at(self, pos) -> tuple[str, object] | None:
        for rect, kind, value in reversed(self._hits):
            if rect.contains(pos):
                return kind, value
        return None

    def _hover_key(self, pos) -> tuple[str, object] | None:
        hit = self._hit_at(pos)
        if hit is None:
            return None
        kind, value = hit
        if kind == "cover":
            return ("cover", str(getattr(value, "id", "")))
        if kind == "chip":
            return ("chip", int(value))
        if kind in ("source", "config"):
            return (kind, None)
        return ("control", str(value))

    def _update_hover(self, pos) -> None:
        key = self._hover_key(pos)
        if key != self._hover:
            self._hover = key
            self.update()
        if key is None:
            self.unsetCursor()
        else:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseMoveEvent(self, event) -> None:
        self._update_hover(event.position())

    def leaveEvent(self, event) -> None:
        if self._hover is not None:
            self._hover = None
            self.update()
        self.unsetCursor()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        if self._covers_row.contains(event.position()):
            delta = event.angleDelta().y()
            if delta:
                step = delta / 120.0 * (COVER + COVER_GAP)
                albums = list(getattr(self._controller, "_albums", None) or [])
                content = len(albums) * (COVER + COVER_GAP) - COVER_GAP
                maximum = max(0.0, content - self._covers_row.width())
                self._scroll = max(0.0, min(maximum, self._scroll - step))
                self.update()
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        hit = self._hit_at(event.position())
        if hit is None:
            return
        kind, value = hit
        if kind == "config":
            self.configure_requested.emit()
            return
        if kind == "source":
            current = str(getattr(self._controller, "_source", "") or "")
            target = "spotify" if current != "spotify" else "navidrome"
            switch = getattr(self._controller, "switch_source", None)
            if callable(switch) and switch(target):
                self.update()
            else:
                self.configure_requested.emit()
            return
        if kind == "control":
            name = {"prev": "_prev_track", "play": "_toggle",
                    "next": "_next_track"}.get(str(value))
            method = getattr(self._controller, name, None)
            if callable(method):
                method()
        else:
            name = "_play_album" if kind == "cover" else "_seek_track"
            method = getattr(self._controller, name, None)
            if callable(method):
                method(value)
        self.update()
