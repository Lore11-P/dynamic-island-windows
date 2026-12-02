from __future__ import annotations

import math

from PySide6.QtGui import QColor, QFont

BG_TOP = QColor(24, 24, 27)
BG_MID = QColor(13, 13, 15)
BG_BOTTOM = QColor(7, 7, 9)
BORDER = QColor(255, 255, 255, 20)
BORDER_SOFT = QColor(255, 255, 255, 12)
HIGHLIGHT = QColor(255, 255, 255, 22)
TEXT = QColor(237, 237, 237)
TEXT2 = QColor(161, 161, 166)
TEXT3 = QColor(122, 122, 128)
TRACK = QColor(255, 255, 255, 18)
ROW_HOVER = QColor(255, 255, 255, 10)

ACCENT = QColor(224, 164, 88)
GREEN = QColor(76, 195, 138)
RED = QColor(229, 72, 77)

ACCENT_MUSIC = ACCENT
ACCENT_DOWNLOAD = ACCENT
ACCENT_STEAM = ACCENT
ACCENT_AGENT = ACCENT
ACCENT_NOTIFY = ACCENT

THEMES: dict[str, dict[str, QColor]] = {
    "notte": {
        "BG_TOP": QColor(24, 24, 27),
        "BG_MID": QColor(13, 13, 15),
        "BG_BOTTOM": QColor(7, 7, 9),
        "BORDER": QColor(255, 255, 255, 20),
        "BORDER_SOFT": QColor(255, 255, 255, 12),
        "HIGHLIGHT": QColor(255, 255, 255, 22),
        "TEXT": QColor(237, 237, 237),
        "TEXT2": QColor(161, 161, 166),
        "TEXT3": QColor(122, 122, 128),
        "TRACK": QColor(255, 255, 255, 18),
        "ROW_HOVER": QColor(255, 255, 255, 10),
        "ACCENT": QColor(224, 164, 88),
        "GREEN": QColor(76, 195, 138),
        "RED": QColor(229, 72, 77),
        "ACCENT_MUSIC": QColor(224, 164, 88),
        "ACCENT_DOWNLOAD": QColor(224, 164, 88),
        "ACCENT_STEAM": QColor(224, 164, 88),
        "ACCENT_AGENT": QColor(224, 164, 88),
        "ACCENT_NOTIFY": QColor(224, 164, 88),
    },
    "chiaro": {
        "BG_TOP": QColor(244, 243, 240),
        "BG_MID": QColor(249, 248, 246),
        "BG_BOTTOM": QColor(255, 255, 255),
        "BORDER": QColor(27, 27, 31, 48),
        "BORDER_SOFT": QColor(27, 27, 31, 24),
        "HIGHLIGHT": QColor(255, 255, 255, 200),
        "TEXT": QColor(27, 27, 31),
        "TEXT2": QColor(85, 85, 94),
        "TEXT3": QColor(107, 107, 115),
        "TRACK": QColor(27, 27, 31, 30),
        "ROW_HOVER": QColor(27, 27, 31, 18),
        "ACCENT": QColor(154, 95, 20),
        "GREEN": QColor(31, 138, 91),
        "RED": QColor(199, 48, 52),
        "ACCENT_MUSIC": QColor(154, 95, 20),
        "ACCENT_DOWNLOAD": QColor(154, 95, 20),
        "ACCENT_STEAM": QColor(154, 95, 20),
        "ACCENT_AGENT": QColor(154, 95, 20),
        "ACCENT_NOTIFY": QColor(154, 95, 20),
    },
    "vetro": {
        "BG_TOP": QColor(24, 24, 27, 236),
        "BG_MID": QColor(13, 13, 15, 238),
        "BG_BOTTOM": QColor(7, 7, 9, 240),
        "BORDER": QColor(255, 255, 255, 72),
        "BORDER_SOFT": QColor(255, 255, 255, 34),
        "HIGHLIGHT": QColor(255, 255, 255, 48),
        "TEXT": QColor(245, 245, 247),
        "TEXT2": QColor(185, 185, 191),
        "TEXT3": QColor(152, 152, 160),
        "TRACK": QColor(255, 255, 255, 24),
        "ROW_HOVER": QColor(255, 255, 255, 14),
        "ACCENT": QColor(224, 164, 88),
        "GREEN": QColor(76, 195, 138),
        "RED": QColor(229, 72, 77),
        "ACCENT_MUSIC": QColor(224, 164, 88),
        "ACCENT_DOWNLOAD": QColor(224, 164, 88),
        "ACCENT_STEAM": QColor(224, 164, 88),
        "ACCENT_AGENT": QColor(224, 164, 88),
        "ACCENT_NOTIFY": QColor(224, 164, 88),
    },
}

_ACTIVE = "notte"


def apply(name: str | None = None) -> str:
    """Switch the paint-time palette; unknown names fall back to notte."""
    global _ACTIVE, BG_TOP, BG_MID, BG_BOTTOM, BORDER, BORDER_SOFT, HIGHLIGHT
    global TEXT, TEXT2, TEXT3, TRACK, ROW_HOVER, ACCENT, GREEN, RED
    global ACCENT_MUSIC, ACCENT_DOWNLOAD, ACCENT_STEAM, ACCENT_AGENT, ACCENT_NOTIFY

    key = str(name or "").strip().lower()
    if key not in THEMES:
        key = "notte"
    palette = THEMES[key]
    BG_TOP = QColor(palette["BG_TOP"])
    BG_MID = QColor(palette["BG_MID"])
    BG_BOTTOM = QColor(palette["BG_BOTTOM"])
    BORDER = QColor(palette["BORDER"])
    BORDER_SOFT = QColor(palette["BORDER_SOFT"])
    HIGHLIGHT = QColor(palette["HIGHLIGHT"])
    TEXT = QColor(palette["TEXT"])
    TEXT2 = QColor(palette["TEXT2"])
    TEXT3 = QColor(palette["TEXT3"])
    TRACK = QColor(palette["TRACK"])
    ROW_HOVER = QColor(palette["ROW_HOVER"])
    ACCENT = QColor(palette["ACCENT"])
    GREEN = QColor(palette["GREEN"])
    RED = QColor(palette["RED"])
    ACCENT_MUSIC = QColor(palette["ACCENT_MUSIC"])
    ACCENT_DOWNLOAD = QColor(palette["ACCENT_DOWNLOAD"])
    ACCENT_STEAM = QColor(palette["ACCENT_STEAM"])
    ACCENT_AGENT = QColor(palette["ACCENT_AGENT"])
    ACCENT_NOTIFY = QColor(palette["ACCENT_NOTIFY"])
    _ACTIVE = key
    return key


def active() -> str:
    return _ACTIVE


FAMILIES = [
    "Segoe UI Variable Text", "Segoe UI Variable Display", "Segoe UI",
    "Inter", "Cantarell", "Noto Sans", "DejaVu Sans", "Arial",
]


def font(px: float, weight: int = QFont.Weight.Normal, spacing: float = 0.0) -> QFont:
    f = QFont()
    f.setFamilies(FAMILIES)
    f.setPixelSize(max(1, int(round(px))))
    f.setWeight(QFont.Weight(weight))
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    try:
        f.setFeature(QFont.Tag("tnum"), 1)
    except Exception:
        pass
    return f


def alpha(color: QColor, a: float) -> QColor:
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(round(a)))))
    return c


def mix(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
        int(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def readable_accent(color: QColor) -> QColor:
    """Lift a sampled colour until it reads well on near-black."""
    c = QColor(color)
    h, s, v, _ = c.getHsvF()
    if h < 0:
        h = 0.0
    s = max(s, 0.50)
    v = max(v, 0.68)
    c = QColor.fromHsvF(h, min(s, 1.0), min(v, 1.0))
    return c


def format_bytes(n: float | int | None) -> str:
    if not n or n <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(n)
    i = 0
    while value >= 1024.0 and i < len(units) - 1:
        value /= 1024.0
        i += 1
    if i == 0:
        return f"{int(value)} B"
    if value >= 100:
        return f"{value:.0f} {units[i]}"
    if value >= 10:
        return f"{value:.1f} {units[i]}"
    return f"{value:.2f} {units[i]}"


def format_speed(n: float | None) -> str:
    if not n or n <= 0:
        return ""
    return format_bytes(n) + "/s"


def format_clock(seconds: float | None) -> str:
    try:
        value = float(seconds) if seconds is not None else 0.0
        s = int(round(value)) if math.isfinite(value) else 0
    except (TypeError, ValueError, OverflowError):
        s = 0
    if s < 0:
        s = 0
    if s >= 3600:
        return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def format_elapsed(seconds: float | None) -> str:
    if not seconds or seconds <= 0:
        return ""
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s // 3600}h {(s % 3600) // 60:02d}m"
