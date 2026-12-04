"""Native record wall for Navidrome: shelf, sleeve, deck and player.

Everything is painted with QPainter (no WebEngine). Click a spine to put the
record on the deck and play it; drag the arm to pick another track. The
password is only used to build the Subsonic token and is never written.
"""
from __future__ import annotations

import hashlib
import json
import math
import os

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetricsF,
                           QGuiApplication, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF,
                           QRadialGradient)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import config, platform, theme
from ..i18n import t
from ..providers import navidrome, spotify
from .dialogs import Dialog

WALL_SIZE = 24
PANEL_W = 1360
PANEL_H = 580
PANEL_RADIUS = 26.0
SOURCE_PATH = config.DATA_DIR / "recordwall-source.json"


def _read_source() -> str:
    try:
        data = json.loads(SOURCE_PATH.read_text(encoding="utf-8"))
        return str(data.get("source") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def _save_source(source: str) -> None:
    try:
        config.ensure_data_dir()
        tmp = SOURCE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps({"source": source}), encoding="utf-8")
        os.replace(tmp, SOURCE_PATH)
    except OSError:
        pass


def _font(px: int, weight: QFont.Weight = QFont.Weight.Normal,
          spacing: float = 0.0) -> QFont:
    font = QFont()
    font.setPixelSize(px)
    font.setWeight(weight)
    if spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return font


def _elide(painter: QPainter, text: str, width: float, font: QFont) -> str:
    return QFontMetricsF(font).elidedText(
        text, Qt.TextElideMode.ElideRight, max(0.0, width))


def _hash_color(key: str) -> QColor:
    digest = hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()
    return QColor.fromHsl(int(digest[:6], 16) % 360, 120, 118)


def _cover_color(pixmap: QPixmap) -> QColor:
    image = pixmap.toImage().scaled(
        1, 1, Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation)
    color = image.pixelColor(0, 0)
    if color.lightness() < 80:
        color = color.lighter(170)
    elif color.lightness() > 220:
        color = color.darker(140)
    return color


def _cover_crop(pixmap: QPixmap, size: int) -> QPixmap:
    """Center-crop the cover to a square so sleeves and labels stay aligned."""
    if pixmap.isNull() or size <= 0:
        return QPixmap()
    scaled = pixmap.scaled(
        size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation)
    x = max(0, (scaled.width() - size) // 2)
    y = max(0, (scaled.height() - size) // 2)
    return scaled.copy(x, y, size, size)


class RecordWallView(QWidget):
    """The painted wall: sleeve, track list, turntable and album rack."""

    album_activated = Signal(object)
    track_activated = Signal(int)
    seek_requested = Signal(int)
    toggle_requested = Signal()
    next_requested = Signal()
    prev_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumSize(760, 340)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._albums: list = []
        self._covers: dict[str, QPixmap] = {}
        self._colors: dict[str, QColor] = {}
        self._focus = None
        self._queue: list = []
        self._index = 0
        self._playing = False
        self._position = 0
        self._duration = 0
        self._hover = -1
        self._hover_track = -1
        self._source = "navidrome"
        self._drag_fraction: float | None = None
        self._media_drag: dict | None = None
        self._angle = 0.0
        self._phase = 0.0
        self._status = ""
        self._hint = t("Passa su un disco \u2014 clic o trascina sul piatto")
        self._albums_scroll = 0.0
        self._tracks_scroll = 0
        self._album_hits: list[tuple[QRectF, int]] = []
        self._track_hits: list[tuple[QRectF, int]] = []
        self._deck = QRectF()
        self._platter = QRectF()
        self._sleeve = QRectF()
        self._stage = QRectF()
        self._rack = QRectF()
        self._tracks_panel = QRectF()

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ------------------------------------------------------------- data
    def set_albums(self, albums: list) -> None:
        self._albums = list(albums)
        self._hover = -1
        if self._focus is not None and not any(
                a.id == self._focus.id for a in self._albums):
            self._focus = None
        self.update()

    def set_source(self, source: str) -> None:
        self._source = "spotify" if source == "spotify" else "navidrome"
        self.update()

    def reset(self) -> None:
        self._albums = []
        self._covers.clear()
        self._colors.clear()
        self._focus = None
        self._queue = []
        self._index = 0
        self._position = 0
        self._duration = 0
        self._hover = -1
        self._hover_track = -1
        self._albums_scroll = 0.0
        self._tracks_scroll = 0
        self._status = ""
        self.update()

    def set_cover(self, cover_art: str, pixmap: QPixmap) -> bool:
        if pixmap.isNull() or cover_art in self._covers:
            return False
        self._covers[cover_art] = pixmap
        self._colors[cover_art] = _cover_color(pixmap)
        self.update()
        return True

    def color_for(self, album) -> QColor:
        return self._colors.get(album.cover_art) or _hash_color(album.id)

    def set_focus(self, album) -> None:
        self._focus = album
        self._queue = []
        self._index = 0
        self._position = 0
        self._duration = 0
        self._status = ""
        self._tracks_scroll = 0
        self._hover_track = -1
        self.update()

    def set_queue(self, tracks: list, index: int) -> None:
        self._queue = list(tracks)
        self._index = max(0, index)
        self._tracks_scroll = 0
        self._hover_track = -1
        self.update()

    def set_index(self, index: int) -> None:
        self._index = max(0, index)
        self.update()

    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        self.update()

    def set_progress(self, position: int, duration: int) -> None:
        self._position = max(0, position)
        self._duration = max(0, duration)
        self.update()

    def set_status(self, status: str) -> None:
        self._status = status or ""
        self.update()

    def focus_album(self):
        if self._hover >= 0 and self._hover < len(self._albums):
            return self._albums[self._hover]
        return self._focus

    # ------------------------------------------------------------ paint
    def _tick(self) -> None:
        if not self.isVisible():
            return
        self._phase += 0.16
        if self._playing:
            self._angle = (self._angle + 3.2) % 360.0
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform)

        self._paint_wall(painter)
        self._layout_areas()
        self._paint_stage(painter)
        self._paint_tracks(painter)
        self._paint_deck(painter)
        self._paint_rack(painter)
        self._paint_media_drag(painter)
        painter.end()

    def _paint_wall(self, painter: QPainter) -> None:
        rect = QRectF(self.rect())
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, theme.BG_TOP)
        gradient.setColorAt(0.6, theme.BG_MID)
        gradient.setColorAt(1.0, theme.BG_BOTTOM)
        painter.fillRect(rect, gradient)

        # Faint vertical boards, so the background reads as a wall.
        painter.setPen(QPen(theme.alpha(theme.TEXT, 7), 1.0))
        step = max(80.0, rect.width() / 11.0)
        x = rect.left() + step
        while x < rect.right():
            painter.drawLine(QPointF(x, rect.top() + 8),
                             QPointF(x, rect.bottom() - 8))
            x += step

    def _layout_areas(self) -> None:
        width = float(self.width())
        height = float(self.height())
        margin = 28.0
        shelf_height = 122.0
        shelf_top = height - shelf_height
        body = QRectF(margin, 12.0, width - 2 * margin,
                      max(220.0, shelf_top - 24.0))

        gap = 22.0
        deck_width = min(350.0, max(300.0, body.width() * 0.27))
        deck_height = min(body.height(), deck_width * 1.08)
        self._deck = QRectF(
            body.right() - deck_width,
            body.center().y() - deck_height / 2.0,
            deck_width, deck_height)

        tracks_width = min(310.0, max(250.0, body.width() * 0.23))
        self._tracks_panel = QRectF(
            self._deck.left() - gap - tracks_width, body.top(),
            tracks_width, body.height())

        stage_width = max(260.0, self._tracks_panel.left() - gap - body.left())
        self._stage = QRectF(body.left(), body.top(), stage_width,
                             body.height())

        side = min(stage_width * 0.82, body.height() * 0.70)
        top = self._stage.top() + max(
            0.0, (self._stage.height() - side - 74.0) / 2.0)
        self._sleeve = QRectF(
            self._stage.center().x() - side / 2.0, top, side, side)

        self._rack = QRectF(margin, shelf_top, width - 2 * margin,
                            shelf_height)

        radius = min(self._deck.width() * 0.31, self._deck.height() * 0.33)
        center = QPointF(self._deck.left() + self._deck.width() * 0.42,
                         self._deck.top() + self._deck.height() * 0.50)
        self._platter = QRectF(center.x() - radius, center.y() - radius,
                               radius * 2.0, radius * 2.0)

    def _paint_stage(self, painter: QPainter) -> None:
        album = self.focus_album()
        sleeve = self._sleeve
        side = sleeve.width()
        painter.setPen(Qt.PenStyle.NoPen)

        if album is None:
            self._paint_empty_sleeve(painter, sleeve)
        else:
            pixmap = self._covers.get(album.cover_art)
            color = self.color_for(album)

            # Vinyl peeking from the sleeve.
            disc = QRectF(sleeve.center().x() + side * 0.16,
                          sleeve.center().y() - side * 0.47,
                          side * 0.94, side * 0.94)
            self._paint_vinyl(painter, disc, color, pixmap, 0.0, False)

            shadow = sleeve.translated(0.0, 10.0)
            painter.setBrush(QColor(0, 0, 0, 70))
            painter.drawRoundedRect(shadow.adjusted(-5, -5, 5, 5), 12, 12)
            if pixmap is not None:
                painter.drawPixmap(
                    sleeve.toRect(),
                    _cover_crop(pixmap, max(64, int(side * self.devicePixelRatioF()))))
            else:
                self._paint_placeholder_cover(painter, sleeve, album, color)
            painter.setPen(QPen(theme.alpha(theme.TEXT, 40), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(sleeve.adjusted(0.5, 0.5, -0.5, -0.5),
                                    10, 10)

        # Now-playing plaque under the sleeve.
        plaque_w = min(self._stage.width() * 0.94, side * 1.18)
        plaque = QRectF(sleeve.center().x() - plaque_w / 2.0,
                        sleeve.bottom() + 14.0, plaque_w, 50.0)
        painter.setPen(QPen(theme.BORDER, 1.0))
        painter.setBrush(theme.alpha(theme.BG_TOP, 238))
        painter.drawRoundedRect(plaque, 11, 11)

        self._paint_eq(painter, QRectF(plaque.left() + 14, plaque.top() + 18,
                                       18, 14))
        title_font = _font(13, QFont.Weight.DemiBold)
        artist_font = _font(11)
        text_x = plaque.left() + 40
        text_w = plaque.width() - 52

        if self._queue:
            track = self._queue[min(self._index, len(self._queue) - 1)]
            title = track.title
            subtitle = track.artist or (album.artist if album else "")
            right = (f"{self._index + 1}/{len(self._queue)}" if self._playing
                     else (t("Apri") if self._source == "spotify"
                           else (t("Scegli") if self._duration <= 0
                                 else t("In pausa"))))
        elif album is not None:
            title = album.title
            subtitle = album.artist
            right = t("Riproduci")
        else:
            title = t("Record Wall")
            subtitle = self._status or t("Scegli un disco dalla mensola")
            right = ""

        painter.setPen(theme.TEXT)
        painter.setFont(title_font)
        painter.drawText(
            QRectF(text_x, plaque.top() + 9, text_w - 60, 17),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            _elide(painter, title, text_w - 60, title_font))
        painter.setPen(theme.TEXT3)
        painter.setFont(artist_font)
        painter.drawText(
            QRectF(text_x, plaque.top() + 26, text_w - 60, 14),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            _elide(painter, subtitle, text_w - 60, artist_font))
        if right:
            painter.setPen(theme.TEXT3)
            painter.setFont(_font(9, QFont.Weight.Medium, 0.8))
            painter.drawText(
                QRectF(plaque.right() - 74, plaque.top() + 17, 60, 14),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                right)

        # Thin progress bar, only while a track is loaded.
        if self._duration > 0:
            track_rect = QRectF(plaque.left() + 14, plaque.bottom() - 8,
                                plaque.width() - 28, 3)
            painter.setBrush(theme.TRACK)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(track_rect, 1.5, 1.5)
            fraction = min(1.0, self._position / self._duration)
            if fraction > 0:
                painter.setBrush(theme.ACCENT)
                painter.drawRoundedRect(
                    QRectF(track_rect.left(), track_rect.top(),
                           track_rect.width() * fraction, track_rect.height()),
                    1.5, 1.5)

        if self._status:
            painter.setFont(_font(10))
            painter.setPen(theme.TEXT3)
            painter.drawText(
                QRectF(self._stage.left(), plaque.bottom() + 12,
                       self._stage.width(), 16),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                _elide(painter, self._status, self._stage.width(), _font(10)))

    def _paint_empty_sleeve(self, painter: QPainter, sleeve: QRectF) -> None:
        side = sleeve.width()
        disc = QRectF(sleeve.center().x() + side * 0.16,
                      sleeve.center().y() - side * 0.47,
                      side * 0.94, side * 0.94)
        self._paint_vinyl(painter, disc, theme.TEXT3, None, 0.0, False)
        painter.setPen(QPen(theme.BORDER, 1.0))
        painter.setBrush(theme.alpha(theme.TEXT, 6))
        painter.drawRoundedRect(sleeve, 10, 10)
        painter.setPen(QPen(theme.alpha(theme.TEXT, 18), 1.0))
        painter.drawRoundedRect(sleeve.adjusted(10, 10, -10, -10), 7, 7)
        painter.setPen(theme.TEXT3)
        painter.setFont(_font(11, QFont.Weight.Medium, 1.6))
        painter.drawText(sleeve, Qt.AlignmentFlag.AlignCenter,
                         "RECORD WALL")

    def _paint_placeholder_cover(self, painter: QPainter, rect: QRectF,
                                 album, color: QColor) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, color)
        gradient.setColorAt(1.0, color.darker(170))
        painter.setBrush(gradient)
        painter.drawRoundedRect(rect, 8, 8)
        pad = rect.width() * 0.08
        painter.setPen(theme.alpha(QColor(255, 255, 255), 210))
        painter.setFont(_font(max(9, int(rect.width() * 0.038)),
                              QFont.Weight.DemiBold, 1.2))
        painter.drawText(
            QRectF(rect.left() + pad, rect.top() + pad,
                   rect.width() - 2 * pad, rect.height() * 0.2),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            _elide(painter, album.artist.upper(),
                   rect.width() - 2 * pad,
                   _font(max(9, int(rect.width() * 0.038)),
                         QFont.Weight.DemiBold, 1.2)))
        painter.setFont(_font(max(13, int(rect.width() * 0.085)),
                              QFont.Weight.Bold))
        painter.drawText(
            QRectF(rect.left() + pad, rect.top() + rect.height() * 0.38,
                   rect.width() - 2 * pad, rect.height() * 0.4),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            | Qt.TextFlag.TextWordWrap,
            album.title)
        painter.setFont(_font(max(8, int(rect.width() * 0.03))))
        painter.drawText(
            QRectF(rect.left() + pad, rect.bottom() - pad - 16,
                   rect.width() - 2 * pad, 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
            " ".join(part for part in (album.year, "LP \u00b7 Stereo") if part))

    def _paint_vinyl(self, painter: QPainter, rect: QRectF, color: QColor,
                     pixmap: QPixmap | None, angle: float,
                     spinning: bool) -> None:
        radius = rect.width() / 2.0
        if radius <= 2:
            return
        center = rect.center()
        painter.save()
        painter.translate(center)
        painter.rotate(angle)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(10, 10, 12))
        painter.drawEllipse(QPointF(0, 0), radius, radius)

        pen = QPen(theme.alpha(QColor(255, 255, 255), 15), 0.8)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        inner = radius * 0.92
        while inner > radius * 0.34:
            painter.drawEllipse(QPointF(0, 0), inner, inner)
            inner -= max(2.0, radius * 0.045)
        painter.setPen(QPen(theme.alpha(QColor(255, 255, 255), 34), 1.2))
        painter.drawArc(QRectF(-radius * 0.9, -radius * 0.9,
                               radius * 1.8, radius * 1.8),
                        int(40 * 16), int(70 * 16))

        label = radius * 0.31
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(0, 0), label, label)
        if pixmap is not None:
            painter.save()
            path = QPainterPath()
            path.addEllipse(QPointF(0, 0), label, label)
            painter.setClipPath(path)
            size = max(16, int(label * 2 * self.devicePixelRatioF()))
            crop = _cover_crop(pixmap, size)
            if not crop.isNull():
                painter.drawPixmap(
                    QRectF(-label, -label, label * 2, label * 2), crop,
                    QRectF(crop.rect()))
            painter.restore()
        painter.setBrush(theme.alpha(QColor(0, 0, 0), 90))
        painter.drawEllipse(QPointF(0, 0), max(2.0, radius * 0.025),
                            max(2.0, radius * 0.025))
        painter.restore()

    def _paint_eq(self, painter: QPainter, rect: QRectF) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        bar_w = 3.0
        gap = 3.0
        for i in range(3):
            if self._playing:
                level = (math.sin(self._phase + i * 1.1) + 1.0) / 2.0
                height = 3.0 + level * (rect.height() - 3.0)
            else:
                height = 3.0
            bar = QRectF(rect.left() + i * (bar_w + gap),
                         rect.bottom() - height, bar_w, height)
            painter.setBrush(theme.ACCENT if self._playing else theme.TEXT3)
            painter.drawRoundedRect(bar, 1.5, 1.5)

    def _paint_deck(self, painter: QPainter) -> None:
        deck = self._deck
        painter.setPen(QPen(theme.BORDER, 1.0))
        gradient = QLinearGradient(deck.topLeft(), deck.bottomRight())
        gradient.setColorAt(0.0, theme.mix(theme.BG_TOP, theme.TEXT, 0.08))
        gradient.setColorAt(1.0, theme.mix(theme.BG_MID, theme.TEXT, 0.02))
        painter.setBrush(gradient)
        painter.drawRoundedRect(deck, 16, 16)
        painter.setPen(QPen(theme.alpha(theme.TEXT, 26), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(
            QPointF(deck.left() + 12, deck.bottom() - 38),
            QPointF(deck.right() - 12, deck.bottom() - 38))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 60))
        painter.drawEllipse(self._platter.adjusted(-4, -4, 4, 4))
        painter.setBrush(QColor(8, 8, 10))
        painter.drawEllipse(self._platter)

        album = self._focus
        color = self.color_for(album) if album else theme.TEXT3
        pixmap = self._covers.get(album.cover_art) if album else None
        self._paint_vinyl(painter, self._platter.adjusted(4, 4, -4, -4),
                          color, pixmap, self._angle, self._playing)

        self._paint_arm(painter)

        label_font = _font(9, QFont.Weight.Medium, 1.4)
        painter.setPen(theme.TEXT3)
        painter.setFont(label_font)
        painter.drawText(
            QRectF(deck.left() + 18, deck.bottom() - 30, deck.width() * 0.6, 14),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "SPOTIFY \u00b7 LIBRERIA" if self._source == "spotify"
            else "SONORA \u00b7 33\u2153")
        if self._queue:
            painter.drawText(
                QRectF(deck.right() - 100, deck.bottom() - 30, 80, 14),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{self._index + 1} / {len(self._queue)}")

        if self._drag_fraction is not None and self._queue:
            index = self._drag_index()
            track = self._queue[index]
            pill = QRectF(self._platter.center().x() - 120,
                          self._platter.top() - 34, 240, 24)
            painter.setPen(QPen(theme.BORDER, 1.0))
            painter.setBrush(theme.alpha(theme.BG_TOP, 242))
            painter.drawRoundedRect(pill, 12, 12)
            painter.setPen(theme.TEXT)
            painter.setFont(_font(10, QFont.Weight.Medium))
            painter.drawText(
                pill.adjusted(12, 0, -12, 0),
                Qt.AlignmentFlag.AlignCenter,
                _elide(painter, f"{index + 1}. {track.title}", pill.width() - 24,
                       _font(10, QFont.Weight.Medium)))

    def _arm_fraction(self) -> float:
        if self._drag_fraction is not None:
            return self._drag_fraction
        if len(self._queue) > 1:
            return self._index / (len(self._queue) - 1)
        return 0.0

    def _paint_arm(self, painter: QPainter) -> None:
        deck, platter = self._deck, self._platter
        pivot = QPointF(deck.right() - 34.0, deck.top() + 30.0)
        length = platter.width() * 0.60 + 44.0
        angle = math.radians(122.0 - 43.0 * self._arm_fraction())
        tip = QPointF(pivot.x() + math.cos(angle) * length,
                      pivot.y() + math.sin(angle) * length)

        painter.setPen(QPen(QColor(0, 0, 0, 90), 7.0,
                            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(pivot + QPointF(2, 3), tip + QPointF(2, 3))
        painter.setPen(QPen(theme.TEXT2, 3.0,
                            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(pivot, tip)

        painter.setPen(QPen(theme.BORDER, 1.0))
        painter.setBrush(theme.TEXT3)
        painter.drawEllipse(pivot, 9.0, 9.0)
        painter.setBrush(theme.BG_TOP)
        painter.drawEllipse(pivot, 4.0, 4.0)

        painter.save()
        painter.translate(tip)
        painter.rotate(math.degrees(angle) + 90.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.TEXT2)
        painter.drawRoundedRect(QRectF(-4.0, -3.0, 18.0, 7.0), 2.0, 2.0)
        painter.setBrush(theme.ACCENT)
        painter.drawRoundedRect(QRectF(10.0, -1.0, 6.0, 4.0), 1.0, 1.0)
        painter.restore()

    def _paint_tracks(self, painter: QPainter) -> None:
        panel = self._tracks_panel
        if panel.width() < 60:
            return
        painter.setPen(QPen(theme.BORDER, 1.0))
        painter.setBrush(theme.alpha(theme.TEXT, 7))
        painter.drawRoundedRect(panel, 13, 13)

        pad = 14.0
        header_h = 54.0
        album = self._focus
        if album is not None:
            title_font = _font(13, QFont.Weight.DemiBold)
            painter.setPen(theme.TEXT)
            painter.setFont(title_font)
            painter.drawText(
                QRectF(panel.left() + pad, panel.top() + 10,
                       panel.width() - 2 * pad - 58, 18),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                _elide(painter, album.title, panel.width() - 2 * pad - 58,
                       title_font))
            meta_font = _font(10)
            painter.setPen(theme.TEXT3)
            painter.setFont(meta_font)
            meta = " \u00b7 ".join(part for part in (album.artist, album.year)
                                  if part)
            painter.drawText(
                QRectF(panel.left() + pad, panel.top() + 29,
                       panel.width() - 2 * pad, 14),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                _elide(painter, meta, panel.width() - 2 * pad, meta_font))
            painter.setFont(_font(8, QFont.Weight.Medium, 1.1))
            painter.setPen(theme.ACCENT if self._source == "spotify"
                           else theme.TEXT3)
            painter.drawText(
                QRectF(panel.right() - pad - 56, panel.top() + 12, 56, 12),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "SPOTIFY" if self._source == "spotify" else "SONORA")
        else:
            painter.setPen(theme.TEXT3)
            painter.setFont(_font(11, QFont.Weight.Medium))
            painter.drawText(
                QRectF(panel.left() + pad, panel.top() + 18,
                       panel.width() - 2 * pad, 20),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                t("Seleziona un disco"))

        painter.setPen(QPen(theme.alpha(theme.TEXT, 18), 1.0))
        painter.drawLine(
            QPointF(panel.left() + pad, panel.top() + header_h),
            QPointF(panel.right() - pad, panel.top() + header_h))

        self._track_hits = []
        if not self._queue:
            painter.setPen(theme.TEXT3)
            painter.setFont(_font(10))
            message = self._status or t("Nessun brano")
            painter.drawText(
                QRectF(panel.left() + pad, panel.top() + header_h,
                       panel.width() - 2 * pad,
                       panel.height() - header_h - 12),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                message)
            return

        row_h = 38.0
        top = panel.top() + header_h + 6.0
        available = max(1, int((panel.bottom() - top - 6.0) / row_h))
        maximum = max(0, len(self._queue) - available)
        self._tracks_scroll = max(0, min(self._tracks_scroll, maximum))
        for row in range(available):
            index = self._tracks_scroll + row
            if index >= len(self._queue):
                break
            track = self._queue[index]
            rect = QRectF(panel.left() + 7, top + row * row_h,
                          panel.width() - 14, row_h - 2)
            current = index == self._index
            hovered = index == self._hover_track
            if current:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.alpha(theme.ACCENT, 32))
                painter.drawRoundedRect(rect, 7, 7)
                painter.setBrush(theme.ACCENT)
                painter.drawRoundedRect(
                    QRectF(rect.left() + 2, rect.top() + 6, 2.5, rect.height() - 12),
                    1.0, 1.0)
            elif hovered:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.alpha(theme.TEXT, 10))
                painter.drawRoundedRect(rect, 7, 7)

            number_font = _font(9, QFont.Weight.Medium, 0.5)
            painter.setFont(number_font)
            painter.setPen(theme.ACCENT if current else theme.TEXT3)
            painter.drawText(
                QRectF(rect.left() + 9, rect.top() + 5, 22, 14),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{index + 1:02d}")

            title_font = _font(11, QFont.Weight.DemiBold if current
                               else QFont.Weight.Normal)
            painter.setPen(theme.TEXT if current else theme.TEXT2)
            painter.setFont(title_font)
            painter.drawText(
                QRectF(rect.left() + 34, rect.top() + 3,
                       rect.width() - 82, 16),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                _elide(painter, track.title, rect.width() - 82, title_font))

            meta_font = _font(9)
            painter.setPen(theme.TEXT3)
            painter.setFont(meta_font)
            seconds = int(getattr(track, "duration", 0) or 0)
            duration = f"{seconds // 60}:{seconds % 60:02d}" if seconds else ""
            painter.drawText(
                QRectF(rect.left() + 34, rect.top() + 19,
                       rect.width() - 82, 12),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                _elide(painter, track.artist or "", rect.width() - 82,
                       meta_font))
            if duration:
                painter.setFont(_font(9))
                painter.setPen(theme.TEXT3)
                painter.drawText(
                    QRectF(rect.right() - 42, rect.top() + 11, 34, 14),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    duration)
            self._track_hits.append((rect, index))

        if len(self._queue) > available:
            bar = QRectF(panel.right() - 4, top + 6, 2,
                         panel.height() - header_h - 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.TRACK)
            painter.drawRoundedRect(bar, 1, 1)
            ratio = available / len(self._queue)
            pos = (self._tracks_scroll / maximum) if maximum else 0.0
            thumb = QRectF(bar.left(), bar.top() + (bar.height() - bar.height() * ratio) * pos,
                           bar.width(), max(18.0, bar.height() * ratio))
            painter.setBrush(theme.alpha(theme.TEXT, 60))
            painter.drawRoundedRect(thumb, 1, 1)

    def _paint_rack(self, painter: QPainter) -> None:
        rack = self._rack
        if rack.width() < 100:
            return
        self._album_hits = []
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.alpha(theme.TEXT, 30))
        plank_top = rack.bottom() - 10.0
        painter.drawRoundedRect(
            QRectF(rack.left() + 24, plank_top, rack.width() - 48, 5), 2.5, 2.5)
        painter.setBrush(theme.alpha(QColor(0, 0, 0), 55))
        painter.drawRect(QRectF(rack.left() + 30, plank_top + 6,
                                rack.width() - 60, 2))

        if not self._albums:
            painter.setPen(theme.TEXT3)
            painter.setFont(_font(10))
            painter.drawText(
                QRectF(rack.left(), rack.top(), rack.width(), 70),
                Qt.AlignmentFlag.AlignCenter,
                self._status or t("Nessun album nella libreria."))
            return

        card_w, cover, gap = 82.0, 64.0, 8.0
        step = card_w + gap
        content = len(self._albums) * step - gap
        viewport = rack.width() - 44.0
        maximum = max(0.0, content - viewport)
        self._albums_scroll = max(0.0, min(self._albums_scroll, maximum))
        start = (rack.center().x() - content / 2.0 if maximum <= 0
                 else rack.left() + 22.0 - self._albums_scroll)
        card_top = rack.top() + 6.0
        clip = QRectF(rack.left() + 10, rack.top(), rack.width() - 20, 104)
        painter.save()
        painter.setClipRect(clip)
        for index, album in enumerate(self._albums):
            left = start + index * step
            if left + card_w < clip.left() - 20 or left > clip.right() + 20:
                continue
            hovered = index == self._hover
            focused = self._focus is not None and album.id == self._focus.id
            lift = 6.0 if hovered else 0.0
            cover_rect = QRectF(left + (card_w - cover) / 2.0,
                                card_top - lift, cover, cover)
            pixmap = self._covers.get(album.cover_art)
            if pixmap is not None:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(0, 0, 0, 60))
                painter.drawRoundedRect(
                    cover_rect.translated(0, 3).adjusted(-1, -1, 1, 1), 4, 4)
                painter.drawPixmap(
                    cover_rect.toRect(),
                    _cover_crop(pixmap, max(32, int(
                        cover * self.devicePixelRatioF()))))
            else:
                color = self.color_for(album)
                painter.setBrush(color)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(cover_rect, 4, 4)
                painter.setPen(theme.alpha(QColor(255, 255, 255), 200))
                painter.setFont(_font(20, QFont.Weight.Bold))
                painter.drawText(cover_rect, Qt.AlignmentFlag.AlignCenter,
                                 album.title[:1].upper())
            if hovered or focused:
                painter.setPen(QPen(
                    theme.ACCENT if focused and not hovered
                    else theme.alpha(theme.TEXT, 190), 1.4))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(cover_rect.adjusted(-1, -1, 1, 1),
                                        5, 5)

            title_font = _font(9, QFont.Weight.DemiBold if focused
                               else QFont.Weight.Normal)
            painter.setPen(theme.TEXT if (hovered or focused) else theme.TEXT2)
            painter.setFont(title_font)
            painter.drawText(
                QRectF(left, card_top + cover + 4, card_w, 14),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                _elide(painter, album.title, card_w, title_font))
            painter.setPen(theme.TEXT3)
            painter.setFont(_font(8))
            painter.drawText(
                QRectF(left, card_top + cover + 17, card_w, 11),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                _elide(painter, album.artist, card_w, _font(8)))
            self._album_hits.append((
                QRectF(left, card_top - 8, card_w, cover + 38), index))
        painter.restore()

        if maximum > 0:
            bar_w = 80.0
            bar = QRectF(rack.center().x() - bar_w / 2.0,
                         rack.bottom() - 2.0, bar_w, 2.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.TRACK)
            painter.drawRoundedRect(bar, 1, 1)
            ratio = viewport / content
            pos = self._albums_scroll / maximum if maximum else 0
            painter.setBrush(theme.alpha(theme.TEXT, 60))
            painter.drawRoundedRect(
                QRectF(bar.left() + (bar.width() - bar.width() * ratio) * pos,
                       bar.top(), max(14.0, bar.width() * ratio), 2.0), 1, 1)

    def _paint_media_drag(self, painter: QPainter) -> None:
        drag = self._media_drag
        if not drag or not drag.get("active"):
            return
        album = drag.get("album")
        if album is None:
            return
        pos = drag.get("pos") or QPointF()
        size = 88.0
        cover = QRectF(pos.x() - size / 2.0, pos.y() - size / 2.0,
                       size, size)
        if self._deck.contains(pos):
            painter.setPen(QPen(theme.ACCENT, 2.0))
            painter.setBrush(theme.alpha(theme.ACCENT, 24))
            painter.drawRoundedRect(self._deck.adjusted(2, 2, -2, -2), 14, 14)

        disc = QRectF(cover.center().x() + 9.0,
                      cover.center().y() - size * 0.54,
                      size * 1.18, size * 1.18)
        self._paint_vinyl(painter, disc, self.color_for(album),
                          self._covers.get(album.cover_art), 0.0, False)
        painter.setBrush(QColor(0, 0, 0, 80))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(cover.translated(0, 6).adjusted(-3, -3, 3, 3),
                                10, 10)
        pixmap = self._covers.get(album.cover_art)
        if pixmap is not None:
            painter.drawPixmap(
                cover.toRect(),
                _cover_crop(pixmap, max(64, int(size * self.devicePixelRatioF()))))
        else:
            self._paint_placeholder_cover(painter, cover, album,
                                          self.color_for(album))
        painter.setPen(QPen(theme.alpha(theme.TEXT, 60), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(cover.adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)

    # ------------------------------------------------------------ mouse
    def _album_at(self, pos: QPointF) -> int:
        for rect, index in reversed(self._album_hits):
            if rect.contains(pos):
                return index
        return -1

    def _track_at(self, pos: QPointF) -> int:
        for rect, index in reversed(self._track_hits):
            if rect.contains(pos):
                return index
        return -1

    def _drag_index(self) -> int:
        if not self._queue:
            return 0
        fraction = 0.0 if self._drag_fraction is None else self._drag_fraction
        return max(0, min(len(self._queue) - 1,
                          round(fraction * (len(self._queue) - 1))))

    def _update_cursor(self, pos: QPointF) -> None:
        if self._drag_fraction is not None:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self._deck.contains(pos):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif (self._album_at(pos) >= 0 or self._track_at(pos) >= 0
              or self._sleeve.contains(pos)):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if self._media_drag is not None:
            drag = self._media_drag
            drag["pos"] = pos
            if not drag.get("active"):
                start = drag.get("start") or pos
                if ((pos - start).x() ** 2 + (pos - start).y() ** 2) >= 36.0:
                    drag["active"] = True
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if drag.get("active"):
                self.update()
                return
        if self._drag_fraction is not None:
            left = self._platter.left()
            width = max(1.0, self._platter.width())
            self._drag_fraction = max(0.0, min(1.0, (pos.x() - left) / width))
            self.update()
            return
        hover = self._album_at(pos)
        track_hover = self._track_at(pos)
        if hover != self._hover or track_hover != self._hover_track:
            self._hover = hover
            self._hover_track = track_hover
            self.update()
        self._update_cursor(pos)

    def wheelEvent(self, event) -> None:
        pos = event.position()
        delta = event.angleDelta().y()
        if self._rack.contains(pos):
            self._albums_scroll -= delta * 0.5
            self.update()
            event.accept()
            return
        if self._tracks_panel.contains(pos) and self._queue:
            self._tracks_scroll -= int(delta / 120) * 2
            self.update()
            event.accept()
            return
        super().wheelEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover != -1 or self._hover_track != -1:
            self._hover = -1
            self._hover_track = -1
            self.update()
        self.unsetCursor()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        if self._deck.contains(pos) and self._queue:
            left = self._platter.left()
            width = max(1.0, self._platter.width())
            self._drag_fraction = max(0.0, min(1.0, (pos.x() - left) / width))
            self.setFocus()
            self.update()
            return
        track = self._track_at(pos)
        if track >= 0:
            self.setFocus()
            self.track_activated.emit(track)
            return
        if self._sleeve.contains(pos):
            album = self.focus_album()
            if album is not None:
                self._media_drag = {
                    "album": album,
                    "start": pos,
                    "pos": pos,
                    "active": False,
                    "origin": "sleeve",
                }
                self.setFocus()
                self.update()
            else:
                self.toggle_requested.emit()
            return
        index = self._album_at(pos)
        if 0 <= index < len(self._albums):
            self._media_drag = {
                "album": self._albums[index],
                "start": pos,
                "pos": pos,
                "active": False,
                "origin": "rack",
            }
            self._hover = index
            self.setFocus()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        drag = self._media_drag
        if drag is not None:
            self._media_drag = None
            if drag.get("active"):
                if self._deck.contains(event.position()):
                    self.album_activated.emit(drag.get("album"))
            else:
                if drag.get("origin") == "sleeve":
                    self.toggle_requested.emit()
                else:
                    self.album_activated.emit(drag.get("album"))
            self.unsetCursor()
            self.update()
            return
        if self._drag_fraction is not None:
            index = self._drag_index()
            self._drag_fraction = None
            self.seek_requested.emit(index)
            self.unsetCursor()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Space:
            self.toggle_requested.emit()
            return
        if key == Qt.Key.Key_Right:
            self.next_requested.emit()
            return
        if key == Qt.Key.Key_Left:
            self.prev_requested.emit()
            return
        super().keyPressEvent(event)


class RecordWallDialog(Dialog):
    """Non-modal record wall window, or an embedded island sub-panel."""

    closed = Signal()
    changed = Signal()

    def __init__(self, parent: QWidget | None = None,
                 embedded: bool = False):
        super().__init__(t("Record Wall"), parent)
        self._embedded = bool(embedded)
        self.setModal(False)
        if self._embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.resize(PANEL_W, PANEL_H)
            self.setMinimumSize(960, 500)
            self.setStyleSheet(
                self.styleSheet() + "\nQDialog { background: transparent; }")
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            self.setWindowFlags(
                Qt.WindowType.Tool
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setStyleSheet(
                self.styleSheet() + "\nQDialog { background: transparent; }")
            self.resize(PANEL_W, PANEL_H)
            self.setMinimumSize(960, 500)
            self._center_on_screen()

        self._provider: navidrome.NavidromeProvider | spotify.SpotifyProvider | None = None
        self._checker: navidrome.NavidromeProvider | None = None
        self._spotify_flow: spotify.SpotifyAuthFlow | None = None
        self._source = _read_source() or "navidrome"
        self._spotify_tokens: dict | None = None
        self._credentials: dict | None = None
        self._albums: list = []
        self._albums_by_id: dict[str, object] = {}
        self._tracks_by_album: dict[str, list] = {}
        self._queue: list = []
        self._index = -1
        self._pending_album = None

        self._player = QMediaPlayer(self)
        self._output = QAudioOutput(self)
        self._output.setVolume(0.8)
        self._player.setAudioOutput(self._output)
        self._player.mediaStatusChanged.connect(self._on_media_status)
        self._player.playbackStateChanged.connect(self._on_playback_state)
        self._player.errorOccurred.connect(self._on_player_error)
        self._player.positionChanged.connect(self._on_position)
        self._player.durationChanged.connect(self._on_duration)

        self._build_ui()

        source = _read_source()
        spotify_tokens = spotify.load_tokens()
        credentials = navidrome.load_credentials()
        if source == "spotify" and spotify_tokens:
            self._start_spotify(spotify_tokens)
        elif source == "navidrome" and credentials:
            self._start_wall(credentials)
        elif spotify_tokens:
            self._start_spotify(spotify_tokens)
        elif credentials:
            self._start_wall(credentials)
        else:
            self._show_connect("")

    def _center_on_screen(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        width = min(self.width(), area.width() - 16)
        height = min(self.height(), area.height() - 16)
        self.resize(width, height)
        self.move(area.center().x() - width // 2, area.top() + 10)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, PANEL_RADIUS, PANEL_RADIUS)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, theme.BG_TOP)
        gradient.setColorAt(0.65, theme.BG_MID)
        gradient.setColorAt(1.0, theme.BG_BOTTOM)
        painter.fillPath(path, gradient)
        painter.setPen(QPen(theme.BORDER, 1.0))
        painter.drawPath(path)
        painter.end()

    # --------------------------------------------------------------- ui
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel(t("Record Wall"))
        title_font = title.font()
        title_font.setPixelSize(19)
        title_font.setWeight(QFont.Weight.DemiBold)
        title.setFont(title_font)
        header.addWidget(title)

        self.header_source = QComboBox()
        self.header_source.addItem("Sonora", "navidrome")
        self.header_source.addItem("Spotify", "spotify")
        self.header_source.setFixedWidth(118)
        self.header_source.setToolTip(t(
            "Scegli se gli album arrivano da Sonora o da Spotify"))
        self.header_source.currentIndexChanged.connect(self._switch_source)
        header.addWidget(self.header_source)

        self.server_label = QLabel("")
        self.server_label.setProperty("muted", True)
        header.addWidget(self.server_label)
        header.addStretch(1)

        self.shuffle_button = QPushButton(t("Rimescola"))
        self.shuffle_button.setToolTip(t("Carica 24 dischi nuovi"))
        self.shuffle_button.setEnabled(False)
        self.shuffle_button.clicked.connect(self._reload_wall)
        header.addWidget(self.shuffle_button)

        self.server_button = QPushButton(t("Connetti\u2026"))
        self.server_button.clicked.connect(self._edit_server)
        header.addWidget(self.server_button)

        self.close_button = QPushButton(t("Chiudi"))
        self.close_button.clicked.connect(self.close)
        header.addWidget(self.close_button)
        root.addLayout(header)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        player_page = QWidget()
        player_layout = QVBoxLayout(player_page)
        player_layout.setContentsMargins(0, 0, 0, 0)
        player_layout.setSpacing(8)

        self.view = RecordWallView()
        self.view.album_activated.connect(self._play_album)
        self.view.track_activated.connect(self._seek_track)
        self.view.seek_requested.connect(self._seek_track)
        self.view.toggle_requested.connect(self._toggle)
        self.view.next_requested.connect(self._next_track)
        self.view.prev_requested.connect(self._prev_track)
        player_layout.addWidget(self.view, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        now = QVBoxLayout()
        now.setSpacing(1)
        self.now_title = QLabel("\u2014")
        now_font = self.now_title.font()
        now_font.setPixelSize(13)
        now_font.setWeight(QFont.Weight.DemiBold)
        self.now_title.setFont(now_font)
        self.now_artist = QLabel("")
        self.now_artist.setProperty("muted", True)
        now.addWidget(self.now_title)
        now.addWidget(self.now_artist)
        bottom.addLayout(now, 1)

        self.prev_button = self._transport_button("prev", t("Brano precedente"))
        self.prev_button.clicked.connect(self._prev_track)
        bottom.addWidget(self.prev_button)

        self.play_button = self._transport_button("play", t("Riproduci"))
        self.play_button.setFixedSize(46, 32)
        self.play_button.clicked.connect(self._toggle)
        bottom.addWidget(self.play_button)

        self.next_button = self._transport_button("next", t("Brano successivo"))
        self.next_button.clicked.connect(self._next_track)
        bottom.addWidget(self.next_button)
        player_layout.addLayout(bottom)
        self.stack.addWidget(player_page)

        connect_page = QWidget()
        connect_layout = QVBoxLayout(connect_page)
        connect_layout.setContentsMargins(0, 0, 0, 0)
        connect_layout.addStretch(1)

        card = QFrame()
        card.setMaximumWidth(470)
        card.setMinimumHeight(470)
        card.setProperty("card", True)
        border = theme.BORDER
        card.setStyleSheet(
            "QFrame[card=\"true\"] { border: 1px solid "
            f"rgba({border.red()},{border.green()},{border.blue()},{border.alpha()});"
            " border-radius: 12px; }")
        form = QVBoxLayout(card)
        form.setContentsMargins(24, 22, 24, 22)
        form.setSpacing(10)

        self.connect_title = QLabel(t("Connetti a Navidrome"))
        connect_title_font = self.connect_title.font()
        connect_title_font.setPixelSize(17)
        connect_title_font.setWeight(QFont.Weight.DemiBold)
        self.connect_title.setFont(connect_title_font)
        form.addWidget(self.connect_title)

        self.source_combo = QComboBox()
        self.source_combo.addItem("Sonora", "navidrome")
        self.source_combo.addItem("Spotify", "spotify")
        self.source_combo.currentIndexChanged.connect(self._source_changed)
        form.addWidget(self._field(t("Sorgente"), self.source_combo))

        self.connect_lede = QLabel(t(
            "Indirizzo del server, utente e password. Viene salvato solo il "
            "token Subsonic, mai la password."))
        self.connect_lede.setProperty("muted", True)
        self.connect_lede.setWordWrap(True)
        form.addWidget(self.connect_lede)

        self.server_edit = QLineEdit()
        self.server_edit.setPlaceholderText("https://music.example.com")
        self.server_edit.setClearButtonEnabled(True)
        self._server_row = self._field(t("Server"), self.server_edit)
        form.addWidget(self._server_row)

        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText(t("utente"))
        self.user_edit.setClearButtonEnabled(True)
        self._user_row = self._field(t("Utente"), self.user_edit)
        form.addWidget(self._user_row)

        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText(t("password"))
        self._password_row = self._field(t("Password"), self.password_edit)
        form.addWidget(self._password_row)
        self.password_edit.returnPressed.connect(self._submit_connect)

        self.client_edit = QLineEdit()
        self.client_edit.setPlaceholderText(t("Client ID dell'app Spotify"))
        self.client_edit.setClearButtonEnabled(True)
        self.client_edit.returnPressed.connect(self._submit_connect)
        self._client_row = self._field(t("Client ID Spotify"), self.client_edit)
        form.addWidget(self._client_row)

        self.spotify_note = QLabel(t(
            "Crea un'app su developer.spotify.com, aggiungi il Redirect URI "
            "http://127.0.0.1:8888/callback e incolla qui il Client ID. "
            "Serve Spotify Premium; per aprire i brani serve l'app Spotify."))
        self.spotify_note.setProperty("muted", True)
        self.spotify_note.setWordWrap(True)
        form.addWidget(self.spotify_note)

        self.spotify_path = QLabel(
            "API: Desktop\\API keys\\spotify\\api.txt \u00b7 token cifrati in tokens.dat")
        self.spotify_path.setProperty("muted", True)
        self.spotify_path.setWordWrap(True)
        self.spotify_path.setTextFormat(Qt.TextFormat.PlainText)
        self.spotify_path.setToolTip(str(spotify.API_PATH))
        self.spotify_path.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.spotify_path.setStyleSheet("font-size: 10px;")
        form.addWidget(self.spotify_path)

        self.connect_error = QLabel("")
        self.connect_error.setWordWrap(True)
        self.connect_error.setStyleSheet(f"color: {theme.RED.name()};")
        form.addWidget(self.connect_error)

        connect_buttons = QHBoxLayout()
        self.cancel_connect = QPushButton(t("Annulla"))
        self.cancel_connect.clicked.connect(self._cancel_connect)
        connect_buttons.addWidget(self.cancel_connect)
        self.guide_button = QPushButton(t("Guida API"))
        self.guide_button.clicked.connect(self._open_api_guide)
        connect_buttons.addWidget(self.guide_button)
        connect_buttons.addStretch(1)
        self.connect_ok = QPushButton(t("Connetti"))
        self.connect_ok.clicked.connect(self._submit_connect)
        connect_buttons.addWidget(self.connect_ok)
        form.addLayout(connect_buttons)

        connect_layout.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        connect_layout.addStretch(1)
        self.stack.addWidget(connect_page)
        self._connect_page = connect_page
        self._player_page = player_page

        self.stack.setCurrentWidget(player_page)
        self.view.setFocus()
        self._source_changed()

    def _field(self, label: str, widget: QWidget) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        caption = QLabel(label)
        caption.setProperty("muted", True)
        layout.addWidget(caption)
        layout.addWidget(widget)
        return box

    def _source_changed(self, *_args) -> None:
        if self._spotify_flow is not None:
            self._spotify_flow.stop()
            self._spotify_flow.deleteLater()
            self._spotify_flow = None
        self.connect_ok.setEnabled(True)
        source = self.source_combo.currentData()
        if hasattr(self, "header_source"):
            self._sync_source(source)
        spotify_mode = source == "spotify"
        for row in (self._server_row, self._user_row, self._password_row):
            row.setVisible(not spotify_mode)
        self._client_row.setVisible(spotify_mode)
        self.spotify_note.setVisible(spotify_mode)
        self.spotify_path.setVisible(spotify_mode)
        self.guide_button.setVisible(spotify_mode)
        if spotify_mode:
            self.connect_title.setText(t("Connetti a Spotify"))
            self.connect_lede.setText(t(
                "Legge solo gli album salvati nella tua libreria Spotify. "
                "Nessuna password: l'accesso avviene nel browser."))
            self.connect_ok.setText(t("Connetti con Spotify"))
            self.client_edit.setFocus()
        else:
            self.connect_title.setText(t("Connetti a Sonora"))
            self.connect_lede.setText(t(
                "Server Sonora/Navidrome, utente e password. Viene salvato "
                "solo il token Subsonic, mai la password."))
            self.connect_ok.setText(t("Connetti"))

    def _switch_source(self, *_args) -> None:
        source = self.header_source.currentData()
        if source == self._source and self._provider is not None:
            return
        if source == "spotify":
            tokens = spotify.load_tokens()
            if tokens:
                self._start_spotify(tokens)
            else:
                self._source = "spotify"
                self._show_connect("")
            return
        credentials = navidrome.load_credentials()
        if credentials:
            self._start_wall(credentials)
        else:
            self._source = "navidrome"
            self._show_connect("")

    def _sync_source(self, source: str) -> None:
        for combo in (getattr(self, "header_source", None),
                      getattr(self, "source_combo", None)):
            if combo is None:
                continue
            index = combo.findData(source)
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, index))
            combo.blockSignals(False)

    def _transport_button(self, kind: str, tooltip: str) -> QPushButton:
        button = QPushButton()
        button.setIcon(self._media_icon(kind))
        button.setIconSize(QSize(18, 18))
        button.setToolTip(tooltip)
        button.setFixedSize(38, 30)
        button.setAutoDefault(False)
        button.setStyleSheet(
            "QPushButton { min-width: 0px; padding: 0px; }")
        return button

    def _media_icon(self, kind: str) -> QIcon:
        size = 18
        ratio = self.devicePixelRatioF() or 1.0
        pixmap = QPixmap(int(size * ratio), int(size * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.TEXT)
        if kind == "play":
            painter.drawPolygon(QPolygonF([
                QPointF(5.5, 3.5), QPointF(15.5, 9.0), QPointF(5.5, 14.5)]))
        elif kind == "pause":
            painter.drawRoundedRect(QRectF(4.5, 3.0, 3.6, 12.0), 1.0, 1.0)
            painter.drawRoundedRect(QRectF(10.0, 3.0, 3.6, 12.0), 1.0, 1.0)
        else:
            back = kind == "prev"
            if back:
                painter.drawPolygon(QPolygonF([
                    QPointF(13.5, 3.5), QPointF(5.0, 9.0),
                    QPointF(13.5, 14.5)]))
                painter.drawRoundedRect(QRectF(3.0, 3.0, 2.6, 12.0), 1.0, 1.0)
            else:
                painter.drawPolygon(QPolygonF([
                    QPointF(4.5, 3.5), QPointF(13.0, 9.0),
                    QPointF(4.5, 14.5)]))
                painter.drawRoundedRect(QRectF(12.4, 3.0, 2.6, 12.0), 1.0, 1.0)
        painter.end()
        return QIcon(pixmap)

    # ---------------------------------------------------------- provider
    def _start_wall(self, credentials: dict,
                    provider: navidrome.NavidromeProvider | None = None) -> None:
        self._stop_provider()
        self._player.stop()
        self._queue = []
        self._index = -1
        self._pending_album = None
        self._tracks_by_album.clear()
        self.view.reset()
        self.now_title.setText("\u2014")
        self.now_artist.setText("")
        self.play_button.setIcon(self._media_icon("play"))
        self.play_button.setToolTip(t("Riproduci"))

        self._credentials = credentials
        self._source = "navidrome"
        _save_source("navidrome")
        self._sync_source("navidrome")
        self.view.set_source("navidrome")
        self._provider = provider or navidrome.NavidromeProvider(credentials, self)
        self._provider.albums_ready.connect(self._on_albums)
        self._provider.album_ready.connect(self._on_tracks)
        self._provider.cover_ready.connect(self._on_cover)
        self._provider.error.connect(self._on_provider_error)

        self.server_label.setText(
            f"Sonora \u00b7 {credentials.get('user', '')}")
        self.server_button.setText(t("Cambia server"))
        self.shuffle_button.setEnabled(True)
        self.stack.setCurrentWidget(self._player_page)
        self.view.setFocus()
        self.view.set_status(t("Carico il muro\u2026"))
        self._provider.load_albums(WALL_SIZE)
        self.changed.emit()

    def _start_spotify(self, tokens: dict) -> None:
        self._stop_provider()
        self._player.stop()
        self._queue = []
        self._index = -1
        self._pending_album = None
        self._tracks_by_album.clear()
        self.view.reset()
        self.view.set_source("spotify")
        self.now_title.setText("\u2014")
        self.now_artist.setText("")
        self.play_button.setIcon(self._media_icon("play"))
        self.play_button.setToolTip(t("Apri in Spotify"))

        self._spotify_tokens = tokens
        self._source = "spotify"
        _save_source("spotify")
        self._sync_source("spotify")
        self._provider = spotify.SpotifyProvider(tokens, self)
        self._provider.albums_ready.connect(self._on_albums)
        self._provider.album_ready.connect(self._on_tracks)
        self._provider.cover_ready.connect(self._on_cover)
        self._provider.error.connect(self._on_provider_error)

        name = str(tokens.get("display_name") or "")
        self.server_label.setText(f"Spotify \u00b7 {name}" if name else "Spotify")
        self.server_button.setText(t("Cambia account"))
        self.shuffle_button.setEnabled(True)
        self.stack.setCurrentWidget(self._player_page)
        self.view.setFocus()
        self.view.set_status(t("Carico il muro\u2026"))
        self._provider.load_albums(WALL_SIZE)
        self.changed.emit()

    def _stop_provider(self) -> None:
        if self._provider is not None:
            try:
                self._provider.stop()
                self._provider.deleteLater()
            except RuntimeError:
                pass
            self._provider = None

    def _on_albums(self, albums: list) -> None:
        if self.sender() is not self._provider:
            return
        self._albums = list(albums)
        self._albums_by_id = {album.id: album for album in self._albums}
        self.view.set_albums(self._albums)
        self.view.set_status("" if self._albums else t("Nessun album nella libreria."))
        if self._albums and self.view.focus_album() is None:
            self.view.set_focus(self._albums[0])
            self.view.set_status(t("Carico i brani\u2026"))
            self._provider.load_album(self._albums[0].id)
        for album in self._albums:
            self._provider.load_cover(album.cover_art)
        self.changed.emit()

    def _on_cover(self, cover_art: str, data: bytes) -> None:
        if self.sender() is not self._provider:
            return
        pixmap = QPixmap()
        if not data or not pixmap.loadFromData(data):
            return
        self.view.set_cover(cover_art, pixmap)
        self.changed.emit()

    def _on_tracks(self, album_id: str, tracks: list) -> None:
        if self.sender() is not self._provider:
            return
        self._tracks_by_album[album_id] = list(tracks)
        album = self._pending_album
        if album is not None and album.id == album_id:
            self._pending_album = None
            self._open_album(album, tracks)
            return
        focused = self.view.focus_album()
        if (not self._queue and focused is not None
                and focused.id == album_id):
            if not tracks:
                self.view.set_status(t("Questo album non ha brani."))
                return
            self._queue = list(tracks)
            self._index = 0
            self.view.set_queue(self._queue, 0)
            self.view.set_progress(0, 0)
            self.now_title.setText(focused.title)
            self.now_artist.setText(
                f"{focused.artist} \u00b7 {len(tracks)} "
                + (t("brani") if len(tracks) != 1 else t("brano")))
            self.view.set_status("")
        self.changed.emit()

    def _on_provider_error(self, message: str) -> None:
        if self.sender() is not self._provider:
            return
        self.view.set_status(message)
        if self._pending_album is not None:
            self._pending_album = None

    # ------------------------------------------------------------ player
    def _play_album(self, album) -> None:
        if self._provider is None:
            return
        self.view.set_focus(album)
        self._queue = []
        self._index = -1
        self._pending_album = album
        self.changed.emit()
        cached = self._tracks_by_album.get(album.id)
        if cached:
            self._pending_album = None
            self._open_album(album, cached)
        else:
            self.view.set_status(t("Carico l'album\u2026"))
            self._provider.load_album(album.id)

    def _open_album(self, album, tracks: list) -> None:
        if not tracks:
            self.view.set_status(t("Questo album non ha brani."))
            return
        self._queue = list(tracks)
        self._index = 0
        self.view.set_focus(album)
        self.view.set_queue(self._queue, 0)
        self.view.set_progress(0, 0)
        if self._source == "spotify":
            self.view.set_playing(False)
            self._update_now_playing(tracks[0])
            self.view.set_status(t(
                "Premi play o trascina la puntina per aprire in Spotify"))
            self.changed.emit()
            return
        self._play_index(0)

    def _play_index(self, index: int) -> None:
        if self._provider is None or not self._queue:
            return
        index = max(0, min(len(self._queue) - 1, index))
        track = self._queue[index]
        self._index = index
        self.view.set_index(index)
        self.view.set_progress(0, 0)
        self._update_now_playing(track)
        if self._source == "spotify":
            self.view.set_playing(False)
            self._open_spotify("track", track.id)
            self.view.set_status(f"{t('Aperto in Spotify')} \u00b7 {track.title}")
            self.changed.emit()
            return
        self._player.setSource(QUrl(self._provider.stream_url(track.id)))
        self._player.play()
        self.view.set_status("")
        self.view.set_playing(True)
        self._provider.scrobble(track.id, False)
        self.changed.emit()

    def _open_spotify(self, kind: str, spotify_id: str) -> None:
        uri = f"spotify:{kind}:{spotify_id}"
        if not QDesktopServices.openUrl(QUrl(uri)):
            QDesktopServices.openUrl(
                QUrl(f"https://open.spotify.com/{kind}/{spotify_id}"))

    def _update_now_playing(self, track=None) -> None:
        if track is None and self._queue:
            track = self._queue[min(self._index, len(self._queue) - 1)]
        if track is None:
            self.now_title.setText("\u2014")
            self.now_artist.setText("")
            return
        self.now_title.setText(track.title)
        self.now_artist.setText(
            f"{track.artist} \u00b7 {self._index + 1}/{len(self._queue)}")

    def _toggle(self) -> None:
        if self._source == "spotify":
            if self._queue:
                self._play_index(self._index if self._index >= 0 else 0)
            elif self.view.focus_album() is not None:
                album = self.view.focus_album()
                self._open_spotify("album", album.id)
                self.view.set_status(t("Aperto in Spotify"))
            return
        if not self._queue:
            if self._pending_album is None and self.view.focus_album() is not None:
                self._play_album(self.view.focus_album())
            return
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            if self._player.source().isEmpty():
                self._play_index(self._index)
            else:
                self._player.play()

    def _next_track(self) -> None:
        if self._queue and self._index + 1 < len(self._queue):
            self._play_index(self._index + 1)

    def _prev_track(self) -> None:
        if not self._queue:
            return
        if self._source == "spotify":
            if self._index > 0:
                self._play_index(self._index - 1)
            return
        if self._player.position() > 3000:
            self._player.setPosition(0)
            return
        if self._index > 0:
            self._play_index(self._index - 1)

    def _seek_track(self, index: int) -> None:
        if not self._queue:
            return
        if self._source == "spotify":
            self._play_index(index)
            return
        if index == self._index:
            self._player.setPosition(0)
            self._player.play()
            return
        self._play_index(index)

    def _reload_wall(self) -> None:
        if self._provider is None:
            return
        self.view.set_status(t("Carico il muro\u2026"))
        self._provider.load_albums(WALL_SIZE)
        self.changed.emit()

    # --------------------------------------------------- player signals
    def _on_media_status(self, status) -> None:
        if self._source != "navidrome":
            return
        if status != QMediaPlayer.MediaStatus.EndOfMedia:
            return
        if self._queue and 0 <= self._index < len(self._queue):
            self._provider and self._provider.scrobble(
                self._queue[self._index].id, True)
        if self._index + 1 < len(self._queue):
            self._play_index(self._index + 1)
            return
        self.view.set_playing(False)
        self.view.set_status(t("Fine lato A"))
        self._player.stop()

    def _on_playback_state(self, state) -> None:
        if self._source != "navidrome":
            return
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.view.set_playing(playing)
        self.play_button.setIcon(self._media_icon("pause" if playing else "play"))
        self.play_button.setToolTip(t("Pausa") if playing else t("Riproduci"))
        if playing:
            self._update_now_playing()
        self.changed.emit()

    def _on_player_error(self, error, message: str) -> None:
        if self._source != "navidrome":
            return
        if error == QMediaPlayer.Error.NoError:
            return
        self.view.set_status(
            t("Errore di riproduzione") + (f": {message}" if message else ""))
        self.view.set_playing(False)

    def _on_position(self, position: int) -> None:
        self.view.set_progress(position, self._player.duration())

    def _on_duration(self, duration: int) -> None:
        self.view.set_progress(self._player.position(), duration)

    # ------------------------------------------------------------ connect
    def _show_connect(self, error: str) -> None:
        credentials = navidrome.load_credentials()
        if credentials:
            self.server_edit.setText(credentials.get("server", ""))
            self.user_edit.setText(credentials.get("user", ""))
        spotify_tokens = spotify.load_tokens()
        if spotify_tokens:
            self.client_edit.setText(str(spotify_tokens.get("client_id") or ""))
        elif not self.client_edit.text().strip():
            self.client_edit.setText(spotify.load_client_id())
        source = "spotify" if (self._source == "spotify"
                               or (spotify_tokens and self._provider is None)) \
            else "navidrome"
        self._sync_source(source)
        self.connect_error.setText(error)
        self.cancel_connect.setVisible(self._provider is not None)
        self.stack.setCurrentWidget(self._connect_page)
        self._source_changed()

    def _cancel_connect(self) -> None:
        if self._spotify_flow is not None:
            self._spotify_flow.stop()
            self._spotify_flow.deleteLater()
            self._spotify_flow = None
        if self._provider is None:
            self.close()
            return
        self.stack.setCurrentWidget(self._player_page)
        self.view.setFocus()

    def _edit_server(self) -> None:
        self._show_connect("")

    def switch_source(self, source: str) -> bool:
        """Switch library source without opening the connect page."""
        if source == "spotify":
            tokens = spotify.load_tokens()
            if not tokens:
                return False
            self._start_spotify(tokens)
            return True
        credentials = navidrome.load_credentials()
        if not credentials:
            return False
        self._start_wall(credentials)
        return True

    def _open_api_guide(self) -> None:
        guide = spotify.KEY_DIR / "GUIDA.txt"
        if not guide.exists():
            guide = spotify.KEY_DIR
        platform.open_path(str(guide))

    def _submit_connect(self) -> None:
        if self.source_combo.currentData() == "spotify":
            self._submit_spotify()
            return
        try:
            credentials = navidrome.make_credentials(
                self.server_edit.text(), self.user_edit.text(),
                self.password_edit.text())
        except navidrome.NavidromeError as exc:
            self.connect_error.setText(str(exc))
            return

        self.connect_error.setText("")
        self.connect_ok.setEnabled(False)
        self.connect_ok.setText(t("Connessione\u2026"))
        checker = navidrome.NavidromeProvider(credentials, self)
        self._checker = checker

        def ok() -> None:
            if self._checker is not checker:
                return
            checker.stop()
            checker.deleteLater()
            self._checker = None
            try:
                navidrome.save_credentials(credentials)
            except navidrome.NavidromeError as exc:
                self.connect_error.setText(str(exc))
                self.connect_ok.setEnabled(True)
                self.connect_ok.setText(t("Connetti"))
                return
            self.password_edit.clear()
            self._start_wall(credentials)

        def failed(message: str) -> None:
            if self._checker is not checker:
                return
            checker.stop()
            checker.deleteLater()
            self._checker = None
            self.connect_error.setText(message or t("Connessione non riuscita."))
            self.connect_ok.setEnabled(True)
            self.connect_ok.setText(t("Connetti"))

        checker.ping_ok.connect(ok)
        checker.ping_failed.connect(failed)
        checker.check()

    def _submit_spotify(self) -> None:
        client_id = self.client_edit.text().strip()
        if not client_id:
            self.connect_error.setText(
                t("Inserisci il Client ID dell'app Spotify."))
            return
        spotify.save_client_id(client_id)
        if self._spotify_flow is not None:
            self._spotify_flow.stop()
            self._spotify_flow.deleteLater()
            self._spotify_flow = None
        self.connect_error.setText("")
        self.connect_ok.setEnabled(False)
        self.connect_ok.setText(t("Apro Spotify\u2026"))
        flow = spotify.SpotifyAuthFlow(self)
        self._spotify_flow = flow

        def ready(tokens: dict) -> None:
            if self._spotify_flow is not flow:
                return
            self._spotify_flow = None
            flow.deleteLater()
            self._start_spotify(tokens)

        def failed(message: str) -> None:
            if self._spotify_flow is not flow:
                return
            self._spotify_flow = None
            flow.deleteLater()
            self.connect_error.setText(message or t("Connessione non riuscita."))
            self.connect_ok.setEnabled(True)
            self.connect_ok.setText(t("Connetti con Spotify"))

        flow.ready.connect(ready)
        flow.failed.connect(failed)
        flow.start(client_id)

    # ------------------------------------------------------------- close
    def stop_playback(self) -> None:
        try:
            self._player.stop()
        except Exception:
            pass
        self.view.set_playing(False)

    def closeEvent(self, event) -> None:
        if self._spotify_flow is not None:
            self._spotify_flow.stop()
            self._spotify_flow.deleteLater()
            self._spotify_flow = None
        try:
            self._player.stop()
        except Exception:
            pass
        if self._embedded:
            self.view.set_playing(False)
            self.hide()
            self.closed.emit()
            event.ignore()
            return
        for provider in (self._checker, self._provider):
            if provider is not None:
                try:
                    provider.stop()
                except RuntimeError:
                    pass
        self._checker = None
        self._provider = None
        super().closeEvent(event)
