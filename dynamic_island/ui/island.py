from __future__ import annotations

import calendar
import ctypes
import datetime
import logging
import math
import os
import subprocess
import time

from PySide6.QtCore import (QEasingCurve, QEvent, QMimeData, QPoint, QPointF,
                            QPropertyAnimation, QRectF, Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import (QBrush, QColor, QDrag, QFont, QFontMetrics, QCursor,
                           QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRegion)
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QWidget

from .. import capture, config, icons, platform, theme
from ..i18n import (DAYS_IT, MONTHS_IT, WEEK_IT, day_name, month_name, t,
                    week_letters)
from ..spring import Ease, Spring
from .art import ArtCache
from .timers import timer_text
from .wheel import ConvertWheel

WINDOW_W = 1400
WINDOW_H = 600
TOP = 10
GAP = 8
MAX_W = 1360
MAX_CARD_H = WINDOW_H - TOP - 24
RECORDWALL_TOP = 70
RECORDWALL_H = RECORDWALL_TOP + 580 + 12

MAP_SOURCES = ("", "opencode", "claude", "codex", "cursor")
MAP_SOURCE_LABELS = {
    "": "Tutte",
    "opencode": "OpenCode",
    "claude": "Claude",
    "codex": "Codex",
    "cursor": "Cursor",
}
PROC_CELLS = (("cpu", 40.0, "CPU"), ("ram", 54.0, "RAM"),
              ("gpu", 38.0, "GPU"), ("net", 34.0, "Rete"))

WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1

_LOG = logging.getLogger("island")


class Island(QWidget):
    focus_changed = Signal(bool)
    screenshot_requested = Signal()
    record_requested = Signal()
    phone_requested = Signal()
    commands_requested = Signal()
    recordwall_requested = Signal()

    def __init__(self, hub, cfg: dict, demo: bool = False):
        super().__init__(None)
        self.hub = hub
        self.cfg = cfg
        self.demo = demo

        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setWindowTitle(config.APP_NAME)
        self.setFixedSize(WINDOW_W, WINDOW_H)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setAcceptDrops(True)
        self.setWindowOpacity(1.0)

        self._art = ArtCache()
        self._fonts: dict[tuple, QFont] = {}
        self._metrics: dict[tuple, QFontMetrics] = {}

        self._pill_rect = QRectF()
        self._circle_rect = QRectF()
        self._buttons: list[tuple[QRectF, str]] = []
        self._row_hits: list[tuple[QRectF, str]] = []
        self._mouse = QPointF(-1000, -1000)

        self.sw = Spring(120.0, 200.0, 28.0)
        self.sh = Spring(36.0, 200.0, 28.0)
        self.sr = Spring(18.0, 200.0, 28.0)
        self.sc = Spring(0.0, 200.0, 28.0)
        self.expand = Ease(0.0, 12.0)
        self.fade = Ease(1.0, 16.0)
        self.icons = Ease(0.0, 14.0)

        self._mode = "idle"
        self._prev_mode: str | None = None
        self._expanded = False
        self._icons_only = False
        self._pinned = False
        self._hover = False
        self._dropping = False
        self._focus_mode = False
        self._convert_wheel: ConvertWheel | None = None
        self._file_drag: dict | None = None
        self._drag_out = False
        self._notification: dict | None = None
        self._notif_start = 0.0
        self._notif_dur = 3.0
        self._approvals_dialog = None

        self._map_view = False
        self._map_source = ""
        self._map_panel = "chats"
        self._map_seen: dict[str, str] = {}
        self._map_session_id: str | None = None
        self._map_pulses: list[dict] = []
        self._recordwall_view = False
        self._recordwall_controller = None
        self._recordwall_close_active = False
        self._recordwall_close_outside = False
        self._recordwall_close_start = 0.0
        self._recordwall_close_from_h = float(RECORDWALL_H)
        self._recordwall_close_from_y = float(RECORDWALL_TOP)
        self._recordwall_close_timer = QTimer(self)
        self._recordwall_close_timer.setInterval(16)
        self._recordwall_close_timer.timeout.connect(self._recordwall_close_tick)
        self._proc_sort = "cpu"

        self._last_touch = time.monotonic()
        self._hidden_auto = False
        self._user_hidden = False
        self._auto_hiding = False
        self._peek_until = 0.0

        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(220)
        self._fade.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._fade.finished.connect(self._on_fade_finished)
        self._fade_target = ""

        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.timeout.connect(self._expand_from_hover)

        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.timeout.connect(self._collapse_from_leave)

        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(200)
        self._cursor_timer.timeout.connect(self._watch_cursor)
        self._cursor_timer.start()

        self._inside_press = False
        self._dialog_open = False
        self._dialog_depth = 0
        self._mouse_down = self._mouse_buttons_down()
        self._outside_timer = QTimer(self)
        self._outside_timer.setInterval(40)
        self._outside_timer.timeout.connect(self._watch_outside_click)
        if platform.IS_WINDOWS:
            self._outside_timer.start()

        self._last_tick = time.monotonic()
        self._last_minute = -1
        self._mask_region = None
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(8)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        self.hub.changed.connect(self._sync)
        self.hub.notify.connect(self.show_notification)
        self.hub.approval_requested.connect(self._on_approval_requested)
        self._sync()
        self._snap_geometry()
        self._update_input_mask(*self._rects())

    # ------------------------------------------------------------------ setup
    def _offset_y(self, geo) -> int:
        try:
            offset = int(self.cfg.get("top_offset", 10))
        except (TypeError, ValueError):
            offset = 10
        y = geo.top() + max(0, offset - TOP)
        return max(geo.top(), min(y, geo.bottom() - self.height() + 1))

    def move_to(self, screen=None) -> None:
        scr = screen or QGuiApplication.primaryScreen()
        if scr is None:
            return
        geo = scr.availableGeometry()
        self.move(geo.center().x() - self.width() // 2, self._offset_y(geo))

    def _snap_geometry(self) -> None:
        w, h, r, c = self._target()
        self.sw.snap(w)
        self.sh.snap(h)
        self.sr.snap(r)
        self.sc.snap(c)

    def _sync(self) -> None:
        mode = self._derive_mode()
        if mode != self._mode:
            self._prev_mode = self._mode
            self._mode = mode
            self.fade.snap(0.0)
        self._track_map()
        self.update()

    def _track_map(self) -> None:
        board = self.hub.workmap
        if not isinstance(board, dict):
            self._map_session_id = None
            self._map_seen = {}
            return
        session = board.get("session") or {}
        sid = session.get("id")
        entries = board.get("entries") or []
        if sid != self._map_session_id:
            self._map_session_id = sid
            self._map_seen = {e.get("id"): e.get("status") for e in entries if e.get("id")}
            self._map_pulses = []
            return
        now = time.monotonic()
        wall = time.time() * 1000.0
        for entry in entries:
            eid = entry.get("id")
            status = entry.get("status")
            if not eid:
                continue
            prev = self._map_seen.get(eid)
            if prev in ("running", "pending") and status in ("done", "error"):
                self._map_pulses.append({
                    "station": entry.get("station"), "t0": now,
                    "back": True, "err": status == "error",
                })
            elif prev is None and status in ("running", "pending"):
                self._map_pulses.append({
                    "station": entry.get("station"), "t0": now,
                    "back": False, "err": False,
                })
            elif prev is None and status in ("done", "error"):
                age = wall - float(entry.get("time_ms") or 0)
                if 0 <= age < 8000:
                    self._map_pulses.append({
                        "station": entry.get("station"), "t0": now,
                        "back": False, "err": status == "error",
                    })
            self._map_seen[eid] = status
        if len(self._map_pulses) > 18:
            self._map_pulses = self._map_pulses[-18:]

    def _derive_mode(self) -> str:
        if self.hub.media:
            split = self._split()
            if split is not None:
                return split[0]
            return "music"
        if self.hub.downloads:
            return "download"
        if self.hub.agents:
            return "agent"
        if any(d.get("connected") for d in self.hub.bluetooth):
            return "bluetooth"
        if self.hub.files:
            return "file"
        return "idle"

    def _split(self):
        if self.hub.media:
            if self.hub.downloads:
                return ("music", None, "download")
            if self.hub.agents:
                return ("music", None, "agent")
            return None
        if self.hub.downloads and self.hub.agents:
            return ("download", self.hub.downloads[0], "agent")
        return None

    def _circle_kind(self) -> str:
        split = self._split()
        return split[2] if split else "music"

    def _hidden_count(self) -> int:
        total = (1 if self.hub.media else 0) + len(self.hub.downloads) + len(self.hub.agents)
        visible = 1 + (1 if self._split() is not None else 0)
        return max(0, total - visible)

    # ------------------------------------------------------------------ timer
    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.05, max(0.001, now - self._last_tick))
        self._last_tick = now
        if self.hub.demo:
            self.hub.demo_tick(dt)

        tw, th, tr, tc = self._target()
        moving = False
        moving |= self.sw.step(tw, dt)
        moving |= self.sh.step(th, dt)
        moving |= self.sr.step(tr, dt)
        moving |= self.sc.step(tc, dt)
        moving |= self.expand.step(1.0 if self._expanded else 0.0, dt)
        moving |= self.icons.step(1.0 if (self._icons_only and not self._expanded) else 0.0, dt)
        if self._mask_supported():
            self._update_input_mask(*self._rects())

        if self._prev_mode is not None:
            moving |= self.fade.step(1.0, dt)
            if self.fade.value > 0.995:
                self._prev_mode = None
                self.fade.snap(1.0)

        if self._notification is not None and now - self._notif_start > self._notif_dur:
            self._notification = None
            self._notif_start = 0.0
            moving = True

        auto_ms = int(self.cfg.get("auto_hide_ms", 0) or 0)
        if (auto_ms > 0 and self.isVisible() and not self._hidden_auto
                and not self._auto_hiding and self._notification is None
                and not self._focus_mode and self._convert_wheel is None
                and not self._recordwall_view
                and not (self._hover or self._dropping or self._drag_out)
                and (now - self._last_touch) * 1000.0 > auto_ms):
            self._fade_out()

        if self._focus_mode:
            if moving:
                self.update()
            return

        if self._expanded and not self._icons_only:
            minute = int(now // 60)
            if minute != self._last_minute:
                self._last_minute = minute
                self.update()

        if not self.isVisible():
            return

        media_playing = bool(self.hub.media and self.hub.media.get("status") == "Playing")
        unknown_dl = any(d.get("progress") is None for d in self.hub.downloads)
        busy = bool(self.hub.agents) or self._notification is not None or unknown_dl
        if moving or media_playing or busy:
            self.update()

    # -------------------------------------------------------------- geometry
    def _target(self) -> tuple[float, float, float, float]:
        if self._focus_mode:
            return (300.0, 60.0, 30.0, 0.0)
        if self._dropping:
            return (400.0, 128.0, 26.0, 0.0)
        if self._notification is not None:
            return (352.0, 60.0, 30.0, 0.0)
        if self._icons_only and not self._expanded:
            count = max(1, len(self._ongoing_items()))
            width = min(340.0, 26.0 + count * 44.0)
            return (width, 52.0, 26.0, 0.0)
        if self._expanded:
            _blocks, height, width = self._layout()
            return (width, height, 28.0, 0.0)
        mode = self._mode
        if mode == "music":
            if self._split() is not None:
                return (304.0, 48.0, 24.0, 46.0)
            return (328.0, 48.0, 24.0, 0.0)
        if mode == "download":
            if self._split() is not None:
                return (304.0, 48.0, 24.0, 46.0)
            return (336.0, 48.0, 24.0, 0.0)
        if mode == "agent":
            if self._split() is not None:
                return (312.0, 48.0, 24.0, 46.0)
            return (344.0, 48.0, 24.0, 0.0)
        if mode == "bluetooth":
            return (300.0, 48.0, 24.0, 0.0)
        if mode == "file":
            return (288.0, 48.0, 24.0, 0.0)
        return (120.0, 36.0, 18.0, 0.0)

    def _ongoing_items(self) -> list[dict]:
        items: list[dict] = []
        media = self.hub.media
        if media:
            items.append({
                "kind": "media",
                "accent": theme.ACCENT_MUSIC,
                "progress": self._media_progress(),
            })
        for download in self.hub.downloads[:2]:
            items.append({
                "kind": "download",
                "accent": download.get("accent") or theme.ACCENT_DOWNLOAD,
                "progress": download.get("progress"),
            })
        for _ in self.hub.agents[:2]:
            items.append({"kind": "agent", "accent": theme.ACCENT_AGENT, "progress": None})
        if self.hub.conversions:
            items.append({"kind": "convert", "accent": theme.ACCENT, "progress": None})
        if self.hub.files:
            items.append({"kind": "files", "accent": theme.ACCENT, "progress": None})
        return items[:6]

    def _nearest_timer(self) -> dict | None:
        timers = [e for e in (getattr(self.hub, "timers", None) or [])
                  if isinstance(e, dict)]
        if not timers:
            return None

        def left(entry: dict) -> float:
            try:
                return float(entry.get("remaining_s") or 0.0)
            except (TypeError, ValueError):
                return 0.0

        timed = [e for e in timers if e.get("kind") in ("countdown", "pomodoro")]
        if timed:
            return min(timed, key=left)
        return timers[0]

    def _radius(self) -> float:
        return max(2.0, min(self.sr.value, self.sh.value / 2.0, self.sw.value / 2.0))

    def _rects(self) -> tuple[QRectF, QRectF]:
        w = max(60.0, self.sw.value)
        h = max(24.0, self.sh.value)
        c = max(0.0, self.sc.value)
        has_circle = c > 0.5
        total = w + (GAP + c if has_circle else 0.0)
        left = (self.width() - total) / 2.0
        pill = QRectF(left, TOP, w, h)
        if has_circle:
            circle = QRectF(left + w + GAP, TOP + (h - c) / 2.0, c, c)
        else:
            circle = QRectF()
        return pill, circle

    # -------------------------------------------------------------- expanded
    def _expanded_height(self) -> float:
        return self._layout()[1]

    def _calendar_rows(self) -> int:
        now = datetime.datetime.now()
        offset = datetime.datetime(now.year, now.month, 1).weekday()
        days = calendar.monthrange(now.year, now.month)[1]
        return max(5, math.ceil((offset + days) / 7.0))

    def _layout(self):
        if self._map_view:
            return self._layout_map()
        pad = 28.0
        gap = 16.0
        top = 16.0
        max_dl = int(self.cfg.get("max_download_rows", 2))
        max_ag = int(self.cfg.get("max_agent_rows", 2))
        max_bt = int(self.cfg.get("max_bluetooth_rows", 2))
        try:
            max_files = max(0, int(self.cfg.get("max_file_rows", 4)))
        except (TypeError, ValueError):
            max_files = 4
        try:
            max_events = max(0, int(self.cfg.get("max_calendar_rows", 3)))
        except (TypeError, ValueError):
            max_events = 3
        events = [e for e in (getattr(self.hub, "calendar", None) or [])
                  if isinstance(e, dict)][:max_events]
        if self._recordwall_view:
            events = []
        quotas = [q for q in (getattr(self.hub, "quotas", None) or [])
                  if isinstance(q, dict)][:6] if self.cfg.get("show_quotas", True) else []
        if self._recordwall_view:
            quotas = []
        quota_rows = len(quotas)
        files = [] if self._recordwall_view else self.hub.files

        def col_clock(file_rows, event_rows, extras):
            rows: list[tuple] = []
            y = top
            rows.append(("clock", y, 40.0, None))
            y += 40.0
            if extras["date"]:
                rows.append(("date", y, 18.0, None))
                y += 18.0 + 10.0
            cal_h = 16.0 + 14.0 + self._calendar_rows() * 22.0 + 4.0
            rows.append(("calendar", y, cal_h, None))
            y += cal_h + 4.0
            if getattr(self.hub, "calendar_error", None):
                rows.append(("calendar_error", y, 16.0, None))
                y += 16.0 + 4.0
            if event_rows:
                shown = events[:event_rows]
                rows.append(("calendar_events", y, len(shown) * 20.0, shown))
                y += len(shown) * 20.0 + 4.0
            if extras["weather"] and self.cfg.get("show_weather", True):
                rows.append(("weather", y, 34.0, None))
                y += 34.0 + 4.0
            if extras["uptime"]:
                rows.append(("uptime", y, 16.0, None))
                y += 16.0
            links = ["map:open"]
            if self.cfg.get("show_clipboard", False):
                links.append("clipboard:open")
            if self.cfg.get("show_timers", True):
                links.append("timers:open")
            if extras["links"] and links:
                rows.append(("links", y, 22.0, links))
                y += 22.0 + 4.0
            if file_rows and files:
                y += 14.0
                rows.append(("file_header", y, 24.0, len(files)))
                y += 24.0
                rows.append(("file_rows", y, file_rows * 40.0, files[:file_rows]))
                y += file_rows * 40.0
            return 252.0, rows

        def col_media():
            rows: list[tuple] = []
            y = top
            if self.hub.media:
                rows.append(("media", y, 128.0, None))
                y += 128.0
            downloads = [] if self._recordwall_view else self.hub.downloads
            if downloads:
                if y > top:
                    y += gap
                rows.append(("dl_header", y, 24.0, len(downloads)))
                y += 24.0
                shown = downloads[:max_dl]
                rows.append(("dl_rows", y, len(shown) * 40.0, shown))
                y += len(shown) * 40.0
            agents = [] if self._recordwall_view else self.hub.agents
            if agents:
                if y > top:
                    y += gap
                rows.append(("ag_header", y, 24.0, len(agents)))
                y += 24.0
                shown = agents[:max_ag]
                rows.append(("ag_rows", y, len(shown) * 40.0, shown))
                y += len(shown) * 40.0
            button_y = max(y + (gap if y > top else 0), 330.0)
            rows.append(("recordwall_button", button_y, 36.0, None))
            y = button_y + 36.0
            return 384.0, rows

        def col_system():
            rows: list[tuple] = []
            y = top
            sysinfo = self.hub.system
            if sysinfo:
                rows.append(("sys_header", y, 24.0, sysinfo.get("cpu_name") or ""))
                y += 24.0
                rows.append(("sys_cells", y, 44.0, sysinfo))
                y += 44.0 + 4.0
                rows.append(("sys_disk", y, 26.0, sysinfo))
                y += 26.0
            battery = self.hub.battery
            if battery and self.cfg.get("show_battery", True):
                rows.append(("sys_battery", y, 22.0, battery))
                y += 22.0
            usage = self.hub.opencode_usage
            if usage and not quota_rows:
                oc_rows, oc_plan = self._opencode_rows(usage)
                if oc_rows:
                    if y > top:
                        y += gap
                    rows.append(("oc_header", y, 24.0, oc_plan))
                    y += 24.0
                    rows.append(("oc_rows", y, len(oc_rows) * 26.0, oc_rows))
                    y += len(oc_rows) * 26.0
            if quota_rows:
                if y > top:
                    y += gap
                rows.append(("qa_header", y, 24.0, quota_rows))
                y += 24.0
                rows.append(("qa_rows", y, quota_rows * 26.0, quotas[:quota_rows]))
                y += quota_rows * 26.0
            if self.cfg.get("show_approvals", True) and not self._recordwall_view:
                if y > top:
                    y += gap
                rows.append(("approvals_link", y, 22.0, self.hub.approvals_count()))
                y += 22.0
            bt = None if self._recordwall_view else self.hub.bluetooth
            if bt:
                if y > top:
                    y += gap
                connected = sum(1 for d in bt if d.get("connected"))
                value = t("spento") if self.hub.bluetooth_radio == "Off" else f"{connected}/{len(bt)}"
                rows.append(("bt_header", y, 24.0, value))
                y += 24.0
                shown = bt[:max_bt]
                rows.append(("bt_rows", y, len(shown) * 40.0, shown))
                y += len(shown) * 40.0
            return 300.0, rows

        def col_processes():
            rows: list[tuple] = []
            y = top
            if not self.cfg.get("show_processes", True):
                return 320.0, rows
            shown = self._process_items()
            rows.append(("proc_header", y, 24.0, None))
            y += 24.0
            if shown:
                rows.append(("proc_rows", y, len(shown) * 24.0, shown))
                y += len(shown) * 24.0
            else:
                rows.append(("proc_empty", y, 40.0, None))
                y += 40.0
            rows.append(("proc_footer", y + 6.0, 16.0, None))
            return 320.0, rows

        def build(file_rows, event_rows, extras):
            columns = [col_clock(file_rows, event_rows, extras)]
            middle = col_media()
            if middle[1]:
                columns.append(middle)
            right = col_system()
            if right[1]:
                columns.append(right)
            if not self._recordwall_view:
                processes = col_processes()
                if processes[1]:
                    columns.append(processes)
            if self._recordwall_view and len(columns) == 3:
                current = (sum(width for width, _rows in columns)
                           + gap * (len(columns) - 1) + 2 * pad)
                extra = max(0.0, 1360.0 - current)
                if extra:
                    columns = [(width + extra / 3.0, rows)
                               for width, rows in columns]

            blocks: list[tuple] = []
            x = pad
            max_y = top
            for width, rows in columns:
                for kind, y, height, data in rows:
                    if data is None:
                        blocks.append((kind, QRectF(x, y, width, height)))
                    else:
                        blocks.append((kind, QRectF(x, y, width, height), data))
                    max_y = max(max_y, y + height)
                x += width + gap
            return blocks, max_y + 16.0, x - gap + pad

        # Worst case (6 calendar weeks, events, weather, links, files) must fit
        # MAX_CARD_H: trim file rows, then events, then optional rows.
        extras = {"date": True, "weather": True, "uptime": True, "links": True}
        file_rows = min(len(files), max_files)
        event_rows = len(events)
        limit = 384.0 if self._recordwall_view else MAX_CARD_H
        while True:
            blocks, height, width = build(file_rows, event_rows, extras)
            if height <= limit:
                return blocks, height, width
            if file_rows > 0:
                file_rows -= 1
            elif event_rows > 0:
                event_rows -= 1
            elif extras["uptime"]:
                extras["uptime"] = False
            elif extras["weather"]:
                extras["weather"] = False
            elif extras["links"]:
                extras["links"] = False
            elif extras["date"]:
                extras["date"] = False
            elif quota_rows > 0:
                quota_rows -= 1
            else:
                return blocks, height, width

    def _layout_map(self):
        pad = 28.0
        top = 16.0
        left_w = 600.0
        right_w = 352.0
        gap = 16.0
        right_x = pad + left_w + gap
        blocks = [
            ("map_header", QRectF(pad, top, left_w, 26.0)),
            ("map_canvas", QRectF(pad, top + 30.0, left_w, 300.0)),
            ("map_feed", QRectF(pad, top + 338.0, left_w, 112.0)),
            ("map_chats_header", QRectF(right_x, top, right_w, 26.0)),
            ("map_chats", QRectF(right_x, top + 30.0, right_w, 400.0)),
        ]
        return blocks, 506.0, pad + left_w + gap + right_w + pad

    def _opencode_rows(self, usage: dict) -> tuple[list[tuple[str, float, bool]], str]:
        go = usage.get("go") if isinstance(usage, dict) else None
        rows: list[tuple[str, float, bool]] = []
        if isinstance(go, dict):
            for label, key in (("5 ore", "rolling"), ("Settimana", "weekly"),
                               ("Mese", "monthly")):
                meter = go.get(key)
                if not isinstance(meter, dict):
                    continue
                try:
                    pct = float(meter.get("percent") or 0.0)
                except (TypeError, ValueError):
                    pct = 0.0
                rows.append((t(label), pct, bool(meter.get("limited"))))
            return rows, "Go"
        for budget in (usage.get("budgets") or [])[:2]:
            if not isinstance(budget, dict):
                continue
            try:
                limit = float(budget.get("limit") or 0.0)
                spent = float(budget.get("spent") or 0.0)
            except (TypeError, ValueError):
                continue
            pct = (spent / limit * 100.0) if limit > 0 else 0.0
            rows.append(("Budget", pct, False))
        return rows, "Console"

    def _process_items(self) -> list[dict]:
        key = self._proc_sort if self._proc_sort in ("cpu", "ram", "gpu", "net") else "cpu"
        items = sorted(
            self.hub.processes,
            key=lambda item: (float(item.get(key) or 0.0),
                              float(item.get("gpu_mem") or 0.0) if key == "gpu" else 0.0),
            reverse=True,
        )
        return items[:max(1, int(self.cfg.get("max_process_rows", 10)))]

    # ---------------------------------------------------------------- paint
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )

        pill, circle = self._rects()
        self._pill_rect = pill
        self._circle_rect = circle
        self._buttons = []
        self._row_hits = []

        if circle.width() > 1.0 and not self._focus_mode:
            self._draw_surface(p, circle, circle.width() / 2.0)
        self._draw_surface(p, pill, self._radius())

        clip = QPainterPath()
        clip.addRoundedRect(pill, self._radius(), self._radius())
        if circle.width() > 1.0:
            cpath = QPainterPath()
            cpath.addEllipse(circle)
            clip = clip.united(cpath)
        p.save()
        p.setClipPath(clip)

        if self._focus_mode:
            self._paint_focus(p, pill)
        elif self._dropping:
            self._paint_drop(p, pill)
        elif self._notification is not None:
            self._paint_notification(p, pill)
        else:
            shown = max(self.expand.value, self.icons.value)
            compact_alpha = max(0.0, 1.0 - shown * 2.2)
            if compact_alpha > 0.01:
                self._paint_compact(p, pill, self._mode, compact_alpha * self.fade.value)
                if self._prev_mode is not None and self.fade.value < 0.999:
                    self._paint_compact(p, pill, self._prev_mode,
                                         compact_alpha * (1.0 - self.fade.value))
            if self.icons.value > 0.01 and not self._expanded:
                a = max(0.0, min(1.0, (self.icons.value - 0.10) / 0.90))
                if a > 0.01:
                    p.save()
                    p.setOpacity(a)
                    self._paint_icons_only(p, pill)
                    p.restore()
            if self._expanded or self.expand.value > 0.01:
                a = max(0.0, min(1.0, (self.expand.value - 0.10) / 0.90))
                if a > 0.01:
                    p.save()
                    p.setOpacity(a)
                    self._paint_expanded(p, pill)
                    p.restore()

        if circle.width() > 1.0 and not self._focus_mode:
            self._paint_circle(p, circle)

        p.restore()

        if circle.width() > 1.0 and not self._focus_mode:
            hidden = self._hidden_count()
            if hidden > 0:
                self._paint_badge(p, circle, hidden)

        p.end()

    def _draw_surface(self, p: QPainter, rect: QRectF, radius: float) -> None:
        radius = max(2.0, min(radius, rect.height() / 2.0, rect.width() / 2.0))
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(10, 0, -1):
            grow = i * 1.4
            a = int(16.0 * (1.0 - i / 10.0) ** 2.2)
            if a <= 0:
                continue
            p.setBrush(QColor(0, 0, 0, a))
            p.drawRoundedRect(rect.adjusted(-grow, -grow, grow, grow),
                              radius + grow, radius + grow)

        grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        grad.setColorAt(0.0, theme.BG_TOP)
        grad.setColorAt(0.5, theme.BG_MID)
        grad.setColorAt(1.0, theme.BG_BOTTOM)
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(rect, radius, radius)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius - 0.5, radius - 0.5)

        top = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + 12))
        top.setColorAt(0.0, theme.HIGHLIGHT)
        top.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(QPen(QBrush(top), 1.0))
        p.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5),
                          max(2.0, radius - 1.5), max(2.0, radius - 1.5))

    # ------------------------------------------------------------ compact
    def _paint_compact(self, p: QPainter, rect: QRectF, mode: str, alpha: float) -> None:
        if alpha <= 0.01:
            return
        p.save()
        p.setOpacity(max(0.0, min(1.0, alpha)))
        if mode == "music":
            self._paint_music_compact(p, rect)
        elif mode == "download":
            self._paint_download_compact(p, rect)
        elif mode == "agent":
            self._paint_agent_compact(p, rect)
        elif mode == "bluetooth":
            self._paint_bluetooth_compact(p, rect)
        elif mode == "file":
            self._paint_file_compact(p, rect)
        else:
            self._paint_idle(p, rect)
        p.restore()

    def _paint_music_compact(self, p: QPainter, rect: QRectF) -> None:
        media = self.hub.media
        if not media:
            return
        pad = 8.0
        art = QRectF(rect.left() + pad, rect.top() + pad, 32, 32)
        self._draw_art(p, art, media, 8.0)

        wave_w = 32.0
        text_x = art.right() + 10.0
        text_w = max(10.0, rect.right() - pad - wave_w - 10.0 - text_x)
        self._text(p, QRectF(text_x, rect.top() + 8, text_w, 16),
                   media.get("title") or t("Sconosciuto"), self._f(12, 600), theme.TEXT,
                   elide=True)
        self._text(p, QRectF(text_x, rect.top() + 26, text_w, 14),
                   media.get("artist") or media.get("app") or "", self._f(11),
                   theme.TEXT2, elide=True)

        playing = media.get("status") == "Playing"
        accent = self._art_accent(media)
        wave = QRectF(rect.right() - pad - wave_w, rect.center().y() - 8.0, wave_w, 16.0)
        icons.triangle_wave(p, wave, accent, time.monotonic() if playing else 0.0, 5, playing)
        self._draw_progress_line(p, rect, self._media_progress(), accent)

    def _paint_download_compact(self, p: QPainter, rect: QRectF) -> None:
        if not self.hub.downloads:
            return
        item = self.hub.downloads[0]
        accent = item.get("accent") or theme.ACCENT
        pad = 8.0
        ring = QRectF(rect.left() + pad, rect.center().y() - 14.0, 28, 28)
        self._draw_ring(p, ring, item.get("progress"), accent, 2.4)
        icons.download(p, ring.adjusted(8.5, 8.5, -8.5, -8.5), accent, 1.4)

        percent = ""
        if item.get("progress") is not None:
            percent = f"{float(item['progress']) * 100:.0f}%"
        right_w = 52.0 if percent else 8.0
        text_x = ring.right() + 10.0
        text_w = max(10.0, rect.right() - pad - right_w - text_x)
        self._text(p, QRectF(text_x, rect.top() + 8, text_w, 16),
                   item.get("name") or t("Download"), self._f(12, 600), theme.TEXT, elide=True)
        subtitle = item.get("subtitle") or ""
        if len(self.hub.downloads) > 1:
            subtitle += f"  +{len(self.hub.downloads) - 1}"
        self._text(p, QRectF(text_x, rect.top() + 26, text_w, 14), subtitle,
                   self._f(11), theme.TEXT2, elide=True)
        if percent:
            self._text(p, QRectF(rect.right() - pad - 48, rect.top() + 9, 48, 16),
                       percent, self._f(12, 500), theme.TEXT,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._draw_progress_line(p, rect, item.get("progress"), accent)

    def _paint_agent_compact(self, p: QPainter, rect: QRectF) -> None:
        if not self.hub.agents:
            return
        item = self.hub.agents[0]
        pad = 8.0
        icon_rect = QRectF(rect.left() + pad, rect.center().y() - 14.0, 28, 28)
        self._draw_agent_icon(p, icon_rect)

        elapsed = theme.format_elapsed(item.get("elapsed"))
        right_w = 42.0 if elapsed else 8.0
        text_x = icon_rect.right() + 10.0
        text_w = max(10.0, rect.right() - pad - right_w - text_x)
        self._text(p, QRectF(text_x, rect.top() + 8, text_w, 16),
                   item.get("activity") or t("working"), self._f(12, 600), theme.TEXT,
                   elide=True)
        line2 = f"{item.get('agent')} \u00b7 {item.get('title')}"
        self._text(p, QRectF(text_x, rect.top() + 26, text_w, 14), line2,
                   self._f(11), theme.TEXT2, elide=True)
        if elapsed:
            self._text(p, QRectF(rect.right() - pad - 40, rect.top() + 9, 40, 16),
                       elapsed, self._f(10), theme.TEXT3,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _paint_file_compact(self, p: QPainter, rect: QRectF) -> None:
        files = self.hub.files
        if not files:
            return
        pad = 8.0
        icon = QRectF(rect.left() + pad, rect.center().y() - 14.0, 28, 28)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.setBrush(theme.alpha(theme.TEXT, 12))
        p.drawRoundedRect(icon, 8.0, 8.0)
        first = files[0]
        if first.get("is_dir"):
            icons.folder_icon(p, icon.adjusted(6, 6, -6, -6), theme.TEXT2, 1.4)
        else:
            icons.file_icon(p, icon.adjusted(6, 6, -6, -6), theme.TEXT2, 1.4)

        tx = icon.right() + 10.0
        tw = rect.right() - pad - tx
        self._text(p, QRectF(tx, rect.top() + 8, tw, 16),
                   first.get("name") or t("File"), self._f(12, 600), theme.TEXT, elide=True)
        count = len(files)
        if count == 1:
            sub = "1 " + t("file")
        else:
            sub = f"{count} " + t("files")
        if not first.get("exists"):
            sub = t("Non trovato")
        self._text(p, QRectF(tx, rect.top() + 26, tw, 14), sub,
                   self._f(11), theme.TEXT2, elide=True)

    def _paint_bluetooth_compact(self, p: QPainter, rect: QRectF) -> None:
        devices = [d for d in self.hub.bluetooth if d.get("connected")]
        if not devices:
            return
        pad = 8.0
        icon = QRectF(rect.left() + pad, rect.center().y() - 14.0, 28, 28)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.setBrush(theme.alpha(theme.TEXT, 12))
        p.drawRoundedRect(icon, 8.0, 8.0)
        icons.bluetooth(p, icon.adjusted(6, 6, -6, -6), theme.TEXT2, 1.4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.GREEN)
        p.drawEllipse(QPointF(icon.right() - 3.5, icon.top() + 3.5), 2.4, 2.4)

        tx = icon.right() + 10.0
        tw = rect.right() - pad - tx
        first = devices[0]
        self._text(p, QRectF(tx, rect.top() + 8, tw, 16),
                   first.get("name") or "Bluetooth", self._f(12, 600), theme.TEXT,
                   elide=True)
        if len(devices) == 1:
            sub = f"{first.get('category') or 'Bluetooth'} \u00b7 {t('Connesso')}"
        else:
            sub = f"{len(devices)} " + t("dispositivi connessi")
        self._text(p, QRectF(tx, rect.top() + 26, tw, 14), sub,
                   self._f(11), theme.TEXT2, elide=True)

    def _paint_idle(self, p: QPainter, rect: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.alpha(theme.TEXT3, 190))
        p.drawEllipse(rect.center(), 3.0, 3.0)

    def _paint_circle(self, p: QPainter, rect: QRectF) -> None:
        kind = self._circle_kind()
        if kind == "music" and self.hub.media:
            media = self.hub.media
            inset = 3.0
            art = rect.adjusted(inset, inset, -inset, -inset)
            playing = media.get("status") == "Playing"
            p.save()
            if not playing:
                p.setOpacity(0.55)
            path = QPainterPath()
            path.addEllipse(art)
            p.setClipPath(path)
            pm, _accent = self._art_for(media)
            p.drawPixmap(art, pm, QRectF(pm.rect()))
            p.restore()

            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(theme.BORDER, 1.0))
            p.drawEllipse(art.adjusted(0.5, 0.5, -0.5, -0.5))
            if not playing:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, 100))
                p.drawEllipse(art)
                icons.play(p, QRectF(rect.center().x() - 7, rect.center().y() - 7, 14, 14),
                           QColor(255, 255, 255, 235))
        elif kind == "download" and self.hub.downloads:
            item = self.hub.downloads[0]
            accent = item.get("accent") or theme.ACCENT
            ring = rect.adjusted(4, 4, -4, -4)
            self._draw_ring(p, ring, item.get("progress"), accent, 2.6)
            icons.download(p, ring.adjusted(9, 9, -9, -9), accent, 1.5)
        else:
            size = rect.width() * 0.42
            icons.prompt(p, QRectF(rect.center().x() - size / 2,
                                   rect.center().y() - size / 2, size, size),
                         theme.TEXT2, 1.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.ACCENT)
            p.drawEllipse(QPointF(rect.right() - 10.0, rect.top() + 10.0), 3.0, 3.0)

    def _paint_badge(self, p: QPainter, circle: QRectF, count: int) -> None:
        label = str(count) if count < 10 else "9+"
        badge = QRectF(circle.right() - 28.0, circle.bottom() - 21.0, 26.0, 17.0)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.setBrush(theme.alpha(theme.BG_BOTTOM, 236))
        p.drawRoundedRect(badge, 4.0, 4.0)
        self._text(p, badge, label, self._f(10, 500), theme.TEXT,
                   align=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

    # ---------------------------------------------------------- notification
    def show_notification(self, payload: dict) -> bool:
        if self._user_hidden or self._focus_mode:
            return False
        if (payload.get("kind") == "volume"
                and (self._expanded or self._pinned or self._hover)):
            # Never collapse a panel the user opened, pinned or is hovering.
            return False
        self._notification = dict(payload)
        self._notif_start = time.monotonic()
        self._notif_dur = max(1.6, float(self.cfg.get("notification_ms", 3000)) / 1000.0)
        self._expanded = False
        self._pinned = False
        self._hover_timer.stop()
        self._leave_timer.stop()
        self._hidden_auto = False
        self._auto_hiding = False
        self._peek_until = 0.0
        self._last_touch = time.monotonic()
        self._fade.stop()
        self._fade_target = ""
        self.setWindowOpacity(1.0)
        self.show()
        self.raise_()
        self.update()
        return True

    def _paint_notification(self, p: QPainter, rect: QRectF) -> None:
        n = self._notification
        if not n:
            return
        elapsed = time.monotonic() - self._notif_start

        def smooth(x: float) -> float:
            x = max(0.0, min(1.0, x))
            return x * x * (3.0 - 2.0 * x)

        fade_in = smooth(elapsed / 0.2) if elapsed >= 0 else 0.0
        fade_out = smooth((self._notif_dur - elapsed) / 0.3)
        p.save()
        p.setOpacity(max(0.0, min(fade_in, fade_out)))
        accent = n.get("accent") or theme.ACCENT

        d = 36.0
        icon_rect = QRectF(rect.left() + 16.0, rect.center().y() - d / 2.0, d, d)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.setBrush(theme.alpha(theme.TEXT, 10))
        p.drawEllipse(icon_rect)
        kind = n.get("kind")
        if kind == "complete":
            icons.check(p, icon_rect.adjusted(10, 10, -10, -10), accent, 1.8)
        elif kind == "download":
            icons.download(p, icon_rect.adjusted(11, 11, -11, -11), accent, 1.6)
        elif kind == "bluetooth":
            icons.bluetooth(p, icon_rect.adjusted(11, 11, -11, -11), accent, 1.5)
        elif kind == "volume":
            icons.volume(p, icon_rect.adjusted(11, 11, -11, -11), accent, 1.5,
                         muted=bool(n.get("muted")))
        elif kind == "notification":
            icons.bell(p, icon_rect.adjusted(11, 11, -11, -11), accent, 1.5)
        elif kind == "approval":
            icons.bell(p, icon_rect.adjusted(11, 11, -11, -11), accent, 1.5)
        elif kind == "error":
            icons.close(p, icon_rect.adjusted(11, 11, -11, -11), accent, 1.6)
        else:
            icons.prompt(p, icon_rect.adjusted(11, 11, -11, -11), accent, 1.5)

        text_x = icon_rect.right() + 12.0
        text_w = rect.right() - text_x - 16.0
        self._text(p, QRectF(text_x, rect.top() + 10, text_w, 18),
                   n.get("title") or "", self._f(13, 600), theme.TEXT, elide=True)
        self._text(p, QRectF(text_x, rect.top() + 29, text_w, 15),
                   n.get("subtitle") or "", self._f(11), theme.TEXT2, elide=True)

        progress = n.get("progress")
        if isinstance(progress, (int, float)) and not isinstance(progress, bool):
            value = max(0.0, min(1.0, float(progress)))
            bar = QRectF(rect.left() + 16.0, rect.bottom() - 10.0,
                         rect.width() - 32.0, 4.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.TRACK)
            p.drawRoundedRect(bar, 2.0, 2.0)
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(bar.left(), bar.top(),
                                     max(2.0, bar.width() * value), 4.0), 2.0, 2.0)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.TRACK)
        if kind != "volume":
            bar = QRectF(rect.left() + 16.0, rect.bottom() - 5.0,
                         rect.width() - 32.0, 2.0)
            p.drawRoundedRect(bar, 1.0, 1.0)
            left = max(0.0, 1.0 - elapsed / max(0.001, self._notif_dur))
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(bar.left(), bar.top(),
                                     bar.width() * left, 2.0), 1.0, 1.0)
        p.restore()

    def _paint_focus(self, p: QPainter, rect: QRectF) -> None:
        accent = theme.ACCENT
        d = 34.0
        icon_rect = QRectF(rect.left() + 14.0, rect.center().y() - d / 2.0, d, d)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.setBrush(theme.alpha(theme.TEXT, 10))
        p.drawEllipse(icon_rect)
        icons.moon(p, icon_rect.adjusted(10, 10, -10, -10), accent, 1.6)

        text_x = icon_rect.right() + 12.0
        text_w = rect.right() - text_x - 16.0
        self._text(p, QRectF(text_x, rect.top() + 10, text_w, 18),
                   t("Concentrazione attiva"), self._f(13, 600), theme.TEXT, elide=True)
        self._text(p, QRectF(text_x, rect.top() + 29, text_w, 15),
                   t("Clicca per disattivare"), self._f(11), theme.TEXT2, elide=True)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.alpha(accent, 170))
        p.drawRoundedRect(QRectF(rect.left() + 16.0, rect.bottom() - 4.0,
                                 rect.width() - 32.0, 2.0), 1.0, 1.0)

    # ------------------------------------------------------------- expanded
    def _paint_icons_only(self, p: QPainter, pill: QRectF) -> None:
        items = self._ongoing_items()
        if not items:
            return
        count = len(items)
        cell = min(46.0, max(38.0, (pill.width() - 16.0) / count))
        total = cell * count
        left = pill.center().x() - total / 2.0
        cy = pill.center().y()
        for index, item in enumerate(items):
            cx = left + cell * (index + 0.5)
            center = QPointF(cx, cy)
            radius = 17.0
            kind = item.get("kind")
            accent = item.get("accent") or theme.ACCENT
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.alpha(theme.TEXT, 8))
            p.drawEllipse(center, radius, radius)
            if kind in ("media", "download", "agent", "convert"):
                ring = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)
                self._draw_ring(p, ring, item.get("progress"), accent, 1.8)
            inner = QRectF(cx - radius + 6.0, cy - radius + 6.0,
                           (radius - 6.0) * 2.0, (radius - 6.0) * 2.0)
            if kind == "media":
                icons.note(p, inner, accent)
            elif kind == "download":
                icons.download(p, inner, accent, 1.4)
            elif kind == "agent":
                icons.prompt(p, inner, accent, 1.3)
            elif kind == "convert":
                icons.convert(p, inner, accent, 1.3)
            elif kind == "files":
                icons.folder_icon(p, inner, theme.TEXT2, 1.3)

    def _paint_expanded(self, p: QPainter, pill: QRectF) -> None:
        blocks, _height, _width = self._layout()
        origin = QPointF(pill.left(), pill.top())
        mouse = self._mouse - origin
        p.save()
        p.translate(origin)
        if self._map_view:
            self._paint_workmap(p, pill, mouse, origin)
            p.restore()
            return
        for block in blocks:
            kind = block[0]
            if kind == "media":
                self._paint_media_expanded(p, block[1], origin)
            elif kind == "clock":
                self._paint_clock(p, block[1])
            elif kind == "date":
                self._paint_date(p, block[1])
            elif kind == "calendar":
                self._paint_calendar(p, block[1])
            elif kind == "calendar_error":
                self._paint_calendar_error(p, block[1])
            elif kind == "calendar_events":
                self._paint_calendar_events(p, block[1], block[2], origin, mouse)
            elif kind == "uptime":
                self._paint_uptime(p, block[1])
            elif kind == "links":
                self._paint_links(p, block[1], block[2], origin, mouse)
            elif kind == "weather":
                self._paint_weather(p, block[1])
            elif kind == "proc_header":
                self._paint_proc_header(p, block[1], origin, mouse)
            elif kind == "proc_rows":
                self._paint_proc_rows(p, block[1], block[2], origin, mouse)
            elif kind == "proc_empty":
                self._paint_proc_empty(p, block[1])
            elif kind == "proc_footer":
                self._paint_proc_footer(p, block[1])
            elif kind == "sys_disk":
                self._paint_sys_disk(p, block[1], block[2])
            elif kind == "sys_battery":
                self._paint_sys_battery(p, block[1], block[2])
            elif kind == "dl_header":
                self._paint_header(p, block[1], t("Download"), block[2])
            elif kind == "dl_rows":
                self._paint_download_rows(p, block[1], block[2], origin, mouse)
            elif kind == "ag_header":
                self._paint_agent_header(p, block[1], block[2], origin, mouse)
            elif kind == "ag_rows":
                self._paint_agent_rows(p, block[1], block[2], origin, mouse)
            elif kind == "recordwall_button":
                self._paint_recordwall_button(p, block[1], origin, mouse)
            elif kind == "oc_header":
                self._paint_header_value(p, block[1], t("OpenCode"), block[2])
            elif kind == "oc_rows":
                self._paint_opencode_rows(p, block[1], block[2])
            elif kind == "qa_header":
                self._paint_header_value(p, block[1], t("Quote AI"), str(block[2]))
            elif kind == "qa_rows":
                self._paint_quota_rows(p, block[1], block[2])
            elif kind == "approvals_link":
                if getattr(self.hub, "approvals_error", None):
                    label = t("Approvazioni non disponibili")
                else:
                    label = f"{t('Approvazioni')} \u00b7 {block[2]}"
                self._paint_link(p, block[1], origin, mouse, label, "approvals:open")
            elif kind == "sys_header":
                self._paint_header_value(p, block[1], t("Sistema"), block[2])
            elif kind == "sys_cells":
                self._paint_system_cells(p, block[1], block[2])
            elif kind == "bt_header":
                self._paint_header_value(p, block[1], t("Bluetooth"), block[2])
            elif kind == "bt_rows":
                self._paint_bluetooth_rows(p, block[1], block[2], origin, mouse)
            elif kind == "file_header":
                self._paint_file_header(p, block[1], block[2], origin, mouse)
            elif kind == "file_rows":
                self._paint_file_rows(p, block[1], block[2], origin, mouse)
            elif kind == "empty":
                self._paint_empty(p, block[1])
        p.restore()

    def _paint_clock(self, p: QPainter, rect: QRectF) -> None:
        now = datetime.datetime.now()
        self._text(p, rect, now.strftime("%H:%M"), self._f(30, 600), theme.TEXT)

    def _paint_date(self, p: QPainter, rect: QRectF) -> None:
        now = datetime.datetime.now()
        text = f"{day_name(now.weekday())} {now.day} {month_name(now.month - 1)}"
        self._text(p, rect, text, self._f(11), theme.TEXT2)

    def _paint_calendar(self, p: QPainter, rect: QRectF) -> None:
        now = datetime.datetime.now()
        title = f"{month_name(now.month - 1, capitalize=True)} {now.year}"
        self._text(p, QRectF(rect.left(), rect.top(), rect.width(), 16.0), title,
                   self._f(11, 600), theme.TEXT2)
        cell_w = rect.width() / 7.0
        y = rect.top() + 18.0
        for index, letter in enumerate(week_letters()):
            self._text(p, QRectF(rect.left() + index * cell_w, y, cell_w, 12.0),
                       letter, self._f(9), theme.TEXT3,
                       align=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        y += 14.0
        offset = datetime.datetime(now.year, now.month, 1).weekday()
        days = calendar.monthrange(now.year, now.month)[1]
        for day in range(1, days + 1):
            index = offset + day - 1
            row, col = divmod(index, 7)
            cell = QRectF(rect.left() + col * cell_w, y + row * 22.0, cell_w, 22.0)
            if day == now.day:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.alpha(theme.ACCENT, 40))
                p.drawRoundedRect(cell.adjusted(2.0, 1.0, -2.0, -1.0), 6.0, 6.0)
                color = theme.ACCENT
                weight = 600
            else:
                color = theme.TEXT2 if col < 5 else theme.TEXT3
                weight = 400
            self._text(p, cell, str(day), self._f(10, weight), color,
                       align=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

    def _paint_calendar_error(self, p: QPainter, rect: QRectF) -> None:
        error = getattr(self.hub, "calendar_error", None)
        if not error:
            return
        self._text(p, rect, t(str(error)), self._f(9.5), theme.ACCENT, elide=True)

    def _calendar_day_stamp(self, moment: datetime.datetime, today) -> str:
        delta = (moment.date() - today).days
        if delta == 0:
            return t("Oggi")
        if delta == 1:
            return t("Domani")
        return f"{day_name(moment.weekday())[:3]} {moment.day}"

    def _calendar_stamp(self, item: dict) -> str:
        try:
            start = float(item.get("start") or 0.0)
        except (TypeError, ValueError):
            start = 0.0
        if start <= 0:
            return t("Tutto il giorno") if item.get("all_day") else ""
        try:
            moment = datetime.datetime.fromtimestamp(start)
        except (OSError, OverflowError, ValueError):
            return ""
        today = datetime.datetime.now().date()
        if item.get("all_day"):
            try:
                end = float(item.get("end") or 0.0)
                end_date = datetime.datetime.fromtimestamp(end).date()
            except (OSError, OverflowError, TypeError, ValueError):
                end_date = moment.date()
            if moment.date() < today < end_date:
                prefix = t("In corso")
            elif moment.date() == today:
                prefix = t("Oggi")
            else:
                prefix = self._calendar_day_stamp(moment, today)
            return f"{prefix} \u00b7 {t('Tutto il giorno')}"
        clock = moment.strftime("%H:%M")
        if moment.date() == today:
            return clock
        return f"{self._calendar_day_stamp(moment, today)} {clock}"

    def _paint_calendar_events(self, p: QPainter, rect: QRectF, items: list[dict],
                               origin: QPointF, mouse: QPointF) -> None:
        for index, item in enumerate(items):
            row = QRectF(rect.left(), rect.top() + index * 20.0, rect.width(), 20.0)
            join = str(item.get("join_url") or "")
            if join and row.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(row.adjusted(-6.0, 0.0, 6.0, 0.0), 6.0, 6.0)
            stamp = self._calendar_stamp(item)
            stamp_font = self._f(9.5 if item.get("all_day") else 10, 500)
            stamp_w = min(row.width() * 0.62,
                          self._metrics_for(stamp_font).horizontalAdvance(stamp) + 6.0)
            right_w = 16.0 if join else 0.0
            self._text(p, QRectF(row.left(), row.top(), stamp_w, row.height()),
                       stamp, stamp_font, theme.TEXT3,
                       elide=True)
            self._text(p, QRectF(row.left() + stamp_w + 4.0, row.top(),
                                 max(10.0, row.width() - stamp_w - 4.0 - right_w),
                                 row.height()),
                       str(item.get("title") or ""), self._f(10), theme.TEXT2,
                       elide=True)
            if join:
                self._text(p, QRectF(row.right() - 14.0, row.top(), 14.0, row.height()),
                           "\u2197", self._f(10, 500), theme.ACCENT,
                           align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._row_hits.append((row.translated(origin),
                                       f"calendar_join:{item.get('id') or ''}"))

    def _paint_uptime(self, p: QPainter, rect: QRectF) -> None:
        info = self.hub.system or {}
        seconds = int(info.get("uptime") or 0)
        if seconds <= 0:
            return
        days, rem = divmod(seconds, 86400)
        hours, rem = divmod(rem, 3600)
        minutes = rem // 60
        if days:
            text = f"{t('Attivo da')} {days}{t('g')} {hours}h"
        elif hours:
            text = f"{t('Attivo da')} {hours}h {minutes}m"
        else:
            text = f"{t('Attivo da')} {minutes}m"
        self._text(p, rect, text, self._f(10), theme.TEXT3)

    def _paint_sys_disk(self, p: QPainter, rect: QRectF, info: dict) -> None:
        total = int(info.get("disk_total") or 0)
        free = int(info.get("disk_free") or 0)
        pct = float(info.get("disk") or 0.0)
        disk_label = t("Disco C:") if platform.IS_WINDOWS else t("Disco /")
        self._text(p, QRectF(rect.left(), rect.top(), 62.0, 22.0), disk_label,
                   self._f(10), theme.TEXT3)
        value = "\u2014"
        if total > 0:
            value = (f"{free / float(2 ** 30):.0f} GB {t('liberi')} / "
                     f"{total / float(2 ** 30):.0f} GB")
        self._text(p, QRectF(rect.left() + 62.0, rect.top(), rect.width() - 62.0, 22.0),
                   value, self._f(10, 500), theme.TEXT2,
                   align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   elide=True)
        bar = QRectF(rect.left(), rect.bottom() - 4.0, rect.width(), 3.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.TRACK)
        p.drawRoundedRect(bar, 1.5, 1.5)
        if pct > 0:
            p.setBrush(theme.RED if pct >= 92.0 else theme.ACCENT)
            p.drawRoundedRect(QRectF(bar.left(), bar.top(),
                                     max(2.0, bar.width() * min(100.0, pct) / 100.0), 3.0),
                              1.5, 1.5)

    def _paint_sys_battery(self, p: QPainter, rect: QRectF, info: dict) -> None:
        try:
            pct = max(0.0, min(100.0, float(info.get("percent") or 0.0)))
        except (TypeError, ValueError):
            pct = 0.0
        charging = bool(info.get("charging"))
        color = theme.GREEN if charging else (theme.RED if pct <= 15.0 else theme.ACCENT)
        body = QRectF(rect.left(), rect.center().y() - 5.0, 18.0, 10.0)
        p.setPen(QPen(theme.TEXT3, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(body, 2.0, 2.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.TEXT3)
        p.drawRoundedRect(QRectF(body.right() + 1.5, body.center().y() - 2.0, 2.0, 4.0),
                          0.8, 0.8)
        inner = body.adjusted(2.0, 2.0, -2.0, -2.0)
        if pct > 0:
            p.setBrush(color)
            p.drawRoundedRect(QRectF(inner.left(), inner.top(),
                                     max(1.5, inner.width() * pct / 100.0), inner.height()),
                              1.0, 1.0)
        self._text(p, QRectF(body.right() + 8.0, rect.top(), 44.0, rect.height()),
                   f"{pct:.0f}%", self._f(10, 500), theme.TEXT2)
        if charging:
            self._text(p, QRectF(rect.left() + 72.0, rect.top(),
                                 max(10.0, rect.width() - 72.0), rect.height()),
                       t("in carica"), self._f(10), theme.TEXT3,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _paint_recordwall_button(self, p: QPainter, rect: QRectF,
                                 origin: QPointF, mouse: QPointF) -> None:
        pill = QRectF(rect.center().x() - 110.0, rect.top(), 220.0, rect.height())
        hover = pill.contains(mouse)
        p.setPen(QPen(theme.ACCENT if hover else theme.BORDER, 1.0))
        p.setBrush(theme.alpha(theme.ACCENT if hover else theme.TEXT,
                               30 if hover else 12))
        p.drawRoundedRect(pill, pill.height() / 2.0, pill.height() / 2.0)
        icon_rect = QRectF(pill.left() + 14.0, pill.center().y() - 8.0, 16.0, 16.0)
        p.save()
        p.translate(icon_rect.center())
        if self._recordwall_view:
            p.rotate(180.0)
        icons.chevron_down(p, QRectF(-8.0, -8.0, 16.0, 16.0),
                           theme.TEXT if hover else theme.TEXT2, 1.7)
        p.restore()
        self._text(p, QRectF(pill.left() + 38.0, pill.top(),
                             pill.width() - 48.0, pill.height()),
                   t("Record wall"), self._f(11, 600),
                   theme.TEXT if hover else theme.TEXT2,
                   align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._buttons.append((pill.translated(origin), "recordwall:toggle"))

    def _paint_media_expanded(self, p: QPainter, rect: QRectF, origin: QPointF) -> None:
        media = self.hub.media
        if not media:
            return
        pad = 16.0
        left = rect.left()
        right = rect.right()
        art = QRectF(left + pad, rect.top(), 64.0, 64.0)
        self._draw_art(p, art, media, 10.0)

        tx = art.right() + 14.0
        tw = right - pad - tx
        self._text(p, QRectF(tx, rect.top() + 2, tw, 20),
                   media.get("title") or "", self._f(15, 600), theme.TEXT, elide=True)
        self._text(p, QRectF(tx, rect.top() + 24, tw, 16),
                   media.get("artist") or "", self._f(12), theme.TEXT2, elide=True)
        line = self.hub.lyrics_line() if self.cfg.get("show_lyrics", True) else ""
        if line:
            self._text(p, QRectF(tx, rect.top() + 42, tw, 14), line, self._f(11),
                       theme.TEXT2, elide=True)
        else:
            album = (media.get("album") or "").strip()
            artist = (media.get("artist") or "").strip()
            if not album or album.lower() == artist.lower():
                album = self._source_label(media)
            self._text(p, QRectF(tx, rect.top() + 42, tw, 14), album, self._f(11),
                       theme.TEXT3, elide=True)

        accent = self._art_accent(media)
        progress = self._media_progress()
        bar = QRectF(left + pad, rect.top() + 76.0, rect.width() - pad * 2.0, 4.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.TRACK)
        p.drawRoundedRect(bar, 2.0, 2.0)
        if progress > 0:
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), max(3.0, bar.width() * progress), 4.0),
                              2.0, 2.0)
            p.setBrush(theme.alpha(theme.TEXT, 230))
            p.drawEllipse(QPointF(bar.left() + bar.width() * progress, bar.center().y()),
                          2.5, 2.5)

        dur = float(media.get("durationSec") or 0.0)
        pos = self.hub.position_now()
        self._text(p, QRectF(left + pad, rect.top() + 84.0, 80, 14), theme.format_clock(pos),
                   self._f(10), theme.TEXT3)
        if dur > 0:
            self._text(p, QRectF(right - pad - 80, rect.top() + 84.0, 80, 14),
                       theme.format_clock(dur), self._f(10), theme.TEXT3,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        cx = rect.center().x()
        cy = rect.top() + 108.0
        prev_r = QRectF(cx - 56.0, cy - 16.0, 32.0, 32.0)
        play_r = QRectF(cx - 18.0, cy - 18.0, 36.0, 36.0)
        next_r = QRectF(cx + 24.0, cy - 16.0, 32.0, 32.0)
        mouse = self._mouse - origin

        for r, name in ((prev_r, "prev"), (play_r, "playpause"), (next_r, "next")):
            self._buttons.append((r.translated(origin), name))

        icons.prev_track(p, prev_r.adjusted(4, 4, -4, -4),
                         theme.TEXT if prev_r.contains(mouse) else theme.TEXT2)
        icons.next_track(p, next_r.adjusted(4, 4, -4, -4),
                         theme.TEXT if next_r.contains(mouse) else theme.TEXT2)

        playing = media.get("status") == "Playing"
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.alpha(theme.TEXT, 255 if play_r.contains(mouse) else 242))
        p.drawEllipse(play_r)
        if playing:
            icons.pause(p, play_r.adjusted(9, 9, -9, -9), theme.BG_MID)
        else:
            icons.play(p, play_r.adjusted(8, 8, -8, -8), theme.BG_MID)

    def _paint_header(self, p: QPainter, rect: QRectF, label: str, count: int) -> None:
        self._paint_header_value(p, rect, label, str(count))

    def _paint_agent_header(self, p: QPainter, rect: QRectF, count: int,
                            origin: QPointF, mouse: QPointF) -> None:
        if rect.contains(mouse):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.ROW_HOVER)
            p.drawRoundedRect(rect.adjusted(-8, 0, 8, 0), 7.0, 7.0)
        self._text(p, rect, t("Agenti"), self._f(11, 500), theme.TEXT3)
        map_label = t("mappa")
        value = f"{count}  \u00b7  {map_label} \u203a" if count else f"{map_label} \u203a"
        self._text(p, rect, value, self._f(10, 500), theme.ACCENT,
                   align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._row_hits.append((rect.translated(origin), "mappanel:agents"))

    def _paint_header_value(self, p: QPainter, rect: QRectF, label: str, value: str) -> None:
        self._text(p, rect, label, self._f(11, 500), theme.TEXT3)
        self._text(p, rect, value, self._f(11, 500), theme.TEXT3,
                   align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _paint_download_rows(self, p: QPainter, rect: QRectF, items: list[dict],
                             origin: QPointF, mouse: QPointF) -> None:
        for i, item in enumerate(items):
            row = QRectF(rect.left(), rect.top() + i * 40.0, rect.width(), 40.0)
            if row.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(row.adjusted(-8, 1, 8, -1), 8.0, 8.0)
            accent = item.get("accent") or theme.ACCENT
            ring = QRectF(row.left(), row.top() + 8.0, 24.0, 24.0)
            self._draw_ring(p, ring, item.get("progress"), accent, 2.2)
            icons.download(p, ring.adjusted(7.0, 7.0, -7.0, -7.0), accent, 1.4)

            percent = ""
            if item.get("progress") is not None:
                percent = f"{float(item['progress']) * 100:.0f}%"
            elif item.get("speed"):
                percent = theme.format_speed(item["speed"])
            tw = row.width() - 32.0 - (62.0 if percent else 0.0)
            self._text(p, QRectF(row.left() + 32.0, row.top() + 1.0, tw, 16),
                       item.get("name") or "", self._f(12, 600), theme.TEXT, elide=True)
            self._text(p, QRectF(row.left() + 32.0, row.top() + 17.0, tw, 14),
                       item.get("subtitle") or "", self._f(11), theme.TEXT2, elide=True)
            if percent:
                self._text(p, QRectF(row.right() - 64.0, row.top() + 1.0, 64.0, 16),
                           percent, self._f(11, 500), theme.TEXT2,
                           align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            bar = QRectF(row.left() + 32.0, row.top() + 34.0, row.width() - 32.0, 2.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.TRACK)
            p.drawRoundedRect(bar, 1.0, 1.0)
            progress = item.get("progress")
            if progress is not None:
                p.setBrush(accent)
                p.drawRoundedRect(QRectF(bar.left(), bar.top(),
                                         max(2.0, bar.width() * float(progress)), 2.0), 1.0, 1.0)
            else:
                p.save()
                p.setClipRect(bar.adjusted(-1, -1, 1, 1))
                seg = bar.width() * 0.30
                t = (time.monotonic() * 0.5) % 1.0
                x = bar.left() + (bar.width() + seg) * t - seg
                p.setBrush(theme.alpha(accent, 190))
                p.drawRoundedRect(QRectF(x, bar.top(), seg, 2.0), 1.0, 1.0)
                p.restore()

            path = item.get("path") or ""
            if path:
                self._row_hits.append((row.translated(origin), f"open:{path}"))

    def _paint_agent_rows(self, p: QPainter, rect: QRectF, items: list[dict],
                          origin: QPointF, mouse: QPointF) -> None:
        for i, item in enumerate(items):
            row = QRectF(rect.left(), rect.top() + i * 40.0, rect.width(), 40.0)
            if row.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(row.adjusted(-8, 1, 8, -1), 8.0, 8.0)
            icon_rect = QRectF(row.left(), row.top() + 8.0, 24.0, 24.0)
            self._draw_agent_icon(p, icon_rect)

            right_w = 64.0
            tw = row.width() - 32.0 - right_w
            agent_font = self._f(12, 500)
            activity_font = self._f(12, 500)
            fm = self._metrics_for(agent_font)
            agent_text = item.get("agent") or "agent"
            agent_w = fm.horizontalAdvance(agent_text)
            p.setFont(agent_font)
            p.setPen(theme.TEXT2)
            p.drawText(QRectF(row.left() + 32.0, row.top() + 1.0, agent_w + 2, 16),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       agent_text)
            sep = "  \u00b7  "
            sep_w = fm.horizontalAdvance(sep)
            remaining = max(10.0, tw - agent_w - sep_w)
            p.setPen(theme.TEXT3)
            p.drawText(QRectF(row.left() + 32.0 + agent_w, row.top() + 1.0, sep_w + 2, 16),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), sep)
            self._text(p, QRectF(row.left() + 32.0 + agent_w + sep_w, row.top() + 1.0,
                                 remaining, 16),
                       item.get("activity") or t("working"), activity_font, theme.TEXT, elide=True)

            self._text(p, QRectF(row.left() + 32.0, row.top() + 17.0, tw, 14),
                       item.get("title") or "", self._f(11), theme.TEXT3, elide=True)

            elapsed = theme.format_elapsed(item.get("elapsed"))
            if elapsed:
                self._text(p, QRectF(row.right() - 64.0, row.top() + 1.0, 64.0, 16),
                           elapsed, self._f(10), theme.TEXT3,
                           align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            total = int(item.get("todos_total") or 0)
            if total:
                todo = f"{int(item.get('todos_done') or 0)}/{total}"
                self._text(p, QRectF(row.right() - 64.0, row.top() + 17.0, 64.0, 14),
                           todo, self._f(10), theme.TEXT3,
                           align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            path = item.get("directory") or ""
            if path:
                self._row_hits.append((row.translated(origin), f"dir:{path}"))

    # ------------------------------------------------------------- work map
    def _paint_links(self, p: QPainter, rect: QRectF, actions: list[str],
                     origin: QPointF, mouse: QPointF) -> None:
        actions = [a for a in actions or [] if a]
        if not actions:
            return
        width = rect.width() / len(actions)
        for index, action in enumerate(actions):
            zone = QRectF(rect.left() + index * width, rect.top(),
                          width - 6.0, rect.height())
            if action == "map:open":
                label = t("Mappa del lavoro")
            elif action == "clipboard:open":
                label = t("Appunti")
            else:
                entry = self._nearest_timer()
                label = timer_text(entry) if entry else t("Timer")
            self._paint_link(p, zone, origin, mouse, label, action)

    def _paint_link(self, p: QPainter, rect: QRectF, origin: QPointF,
                    mouse: QPointF, label: str, action: str) -> None:
        if rect.contains(mouse):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.ROW_HOVER)
            p.drawRoundedRect(rect.adjusted(-8, 0, 8, 0), 7.0, 7.0)
        self._text(p, QRectF(rect.left(), rect.top(), rect.width() - 18.0, rect.height()),
                   label, self._f(11.5, 500), theme.TEXT2, elide=True)
        cx = rect.right() - 7.0
        cy = rect.center().y()
        p.setPen(QPen(theme.TEXT3, 1.5))
        p.drawLine(QPointF(cx - 2.0, cy - 4.0), QPointF(cx + 2.0, cy))
        p.drawLine(QPointF(cx + 2.0, cy), QPointF(cx - 2.0, cy + 4.0))
        self._row_hits.append((rect.translated(origin), action))

    def _paint_weather(self, p: QPainter, rect: QRectF) -> None:
        weather = self.hub.weather
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.alpha(theme.TEXT, 5))
        p.drawRoundedRect(rect, 8.0, 8.0)
        if not weather:
            self._text(p, rect.adjusted(10, 0, -10, 0), t("Meteo in caricamento\u2026"),
                       self._f(10), theme.TEXT3)
            return
        icon_rect = QRectF(rect.left() + 4.0, rect.center().y() - 13.0, 26.0, 26.0)
        pixmap = icons.kubai(str(weather.get("icon") or "sun"))
        if pixmap is not None:
            p.drawPixmap(icon_rect, pixmap, QRectF(pixmap.rect()))
        temp = QRectF(icon_rect.right() + 4.0, rect.top(), 44.0, rect.height())
        self._text(p, temp, f"{float(weather.get('temp') or 0):.0f}\u00b0",
                   self._f(15, 600), theme.TEXT)
        city = str(weather.get("city") or "")
        city_w = 76.0 if city else 0.0
        desc = QRectF(temp.right(), rect.top(), max(10.0, rect.width() - temp.right()
                                                    + rect.left() - 10.0 - city_w), rect.height())
        self._text(p, desc, str(weather.get("desc") or ""), self._f(10), theme.TEXT2, elide=True)
        if city:
            self._text(p, QRectF(rect.right() - city_w - 8.0, rect.top(), city_w, rect.height()),
                       city, self._f(9), theme.TEXT3, elide=True,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    @staticmethod
    def _proc_cells(rect: QRectF) -> dict[str, QRectF]:
        cells: dict[str, QRectF] = {}
        x = rect.right()
        for key, width, _label in reversed(PROC_CELLS):
            x -= width
            cells[key] = QRectF(x, rect.top(), width, rect.height())
        return cells

    def _paint_proc_header(self, p: QPainter, rect: QRectF, origin: QPointF,
                           mouse: QPointF) -> None:
        cells = self._proc_cells(rect)
        pixmap = icons.kubai("cpu")
        if pixmap is not None:
            p.drawPixmap(QRectF(rect.left(), rect.center().y() - 8.0, 16.0, 16.0),
                         pixmap, QRectF(pixmap.rect()))
        self._text(p, QRectF(rect.left() + 20.0, rect.top(), cells["cpu"].left() - rect.left()
                             - 20.0, rect.height()),
                   t("Processi"), self._f(11, 500), theme.TEXT3, elide=True)
        for key, _width, label in PROC_CELLS:
            cell = cells[key]
            active = self._proc_sort == key
            if active:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.alpha(theme.ACCENT, 26))
                p.drawRoundedRect(cell.adjusted(2, 2, -2, -2), 6.0, 6.0)
            elif cell.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(cell.adjusted(2, 2, -2, -2), 6.0, 6.0)
            self._text(p, cell.adjusted(0, 0, -3, 0), t(label), self._f(9, 600),
                       theme.ACCENT if active else theme.TEXT3,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._buttons.append((cell.translated(origin), f"procsort:{key}"))

    def _paint_proc_rows(self, p: QPainter, rect: QRectF, items: list[dict],
                         origin: QPointF, mouse: QPointF) -> None:
        for index, item in enumerate(items):
            row = QRectF(rect.left(), rect.top() + index * 24.0, rect.width(), 24.0)
            cells = self._proc_cells(row)
            if row.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(row.adjusted(-8, 1, 8, -1), 7.0, 7.0)
            self._text(p, QRectF(row.left(), row.top(), cells["cpu"].left() - row.left() - 4.0,
                                 row.height()),
                       item.get("name") or t("Processo"), self._f(10.5, 500), theme.TEXT,
                       elide=True)
            values = {
                "cpu": f"{float(item.get('cpu') or 0.0):.0f}%",
                "ram": theme.format_bytes(item.get("ram")),
                "gpu": f"{float(item.get('gpu') or 0.0):.0f}%",
                "net": str(int(item.get("net") or 0)),
            }
            for key, _width, _label in PROC_CELLS:
                cell = cells[key]
                self._text(p, cell.adjusted(0, 0, -3, 0), values[key], self._f(9.5),
                           theme.TEXT2 if key == self._proc_sort else theme.TEXT3,
                           align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _paint_proc_empty(self, p: QPainter, rect: QRectF) -> None:
        self._text(p, rect, t("Nessun processo"), self._f(10), theme.TEXT3,
                   align=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

    def _paint_proc_footer(self, p: QPainter, rect: QRectF) -> None:
        count = int(self.hub.processes_count or 0)
        if count:
            self._text(p, rect, f"{count} {t('processi')}", self._f(9), theme.TEXT3)
        rate = self.hub.net_rate
        if rate and rate > 0:
            self._text(p, rect, t("rete") + " " + theme.format_speed(rate), self._f(9),
                       theme.TEXT3, align=Qt.AlignmentFlag.AlignRight
                       | Qt.AlignmentFlag.AlignVCenter)

    def _map_positions(self, rect: QRectF):
        center = QPointF(rect.center().x(), rect.center().y() + 6.0)
        radius = max(60.0, min(rect.width() / 2.0 - 90.0, rect.height() / 2.0 - 45.0))
        board = self.hub.workmap or {}
        stations = board.get("stations") or []
        positions = {}
        count = max(1, len(stations))
        for index, station in enumerate(stations):
            angle = -math.pi / 2.0 + index * 2.0 * math.pi / count
            positions[station.get("id")] = QPointF(
                center.x() + math.cos(angle) * radius,
                center.y() + math.sin(angle) * radius,
            )
        return center, positions

    @staticmethod
    def _short_elapsed(value) -> str:
        if value is None:
            return ""
        try:
            value = float(value)
        except (TypeError, ValueError):
            return ""
        if value <= 0:
            return ""
        if value < 10:
            return f"{value:.1f}s"
        return theme.format_elapsed(value)

    def _paint_workmap(self, p: QPainter, pill: QRectF, mouse: QPointF,
                       origin: QPointF) -> None:
        blocks = self._layout_map()[0]
        rects = {block[0]: block[1] for block in blocks}
        board = self.hub.workmap if isinstance(self.hub.workmap, dict) else {}
        session = board.get("session") or {}
        model = session.get("model") or {}

        header = rects["map_header"]
        self._text(p, QRectF(header.left(), header.top(), 172.0, header.height()),
                   t("Mappa del lavoro"), self._f(13, 600), theme.TEXT)
        title = session.get("title") or t("nessuna chat")
        self._text(p, QRectF(header.left() + 176.0, header.top(), header.width() - 268.0,
                             header.height()),
                   "\u00b7 " + title, self._f(10.5), theme.TEXT3, elide=True)
        back = QRectF(header.right() - 86.0, header.top() + 2.0, 86.0, 22.0)
        if back.contains(mouse):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.ROW_HOVER)
            p.drawRoundedRect(back, 7.0, 7.0)
        self._text(p, back, "\u2039 " + t("Indietro"), self._f(10.5), theme.TEXT2,
                   align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._buttons.append((back.translated(origin), "map:close"))

        canvas = rects["map_canvas"]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.alpha(theme.TEXT, 4))
        p.drawRoundedRect(canvas, 14.0, 14.0)

        if not board:
            self._text(p, canvas.adjusted(20, 0, -20, 0), t("Nessuna chat OpenCode"),
                       self._f(12), theme.TEXT3,
                       align=Qt.AlignmentFlag.AlignCenter)
        else:
            meta = model.get("name") or ""
            steps = int(board.get("steps") or 0)
            if steps:
                meta = (f"{meta} \u00b7 {steps} {t('passi')}" if meta
                        else f"{steps} {t('passi')}")
            self._text(p, QRectF(canvas.left() + 12.0, canvas.top() + 6.0,
                                 canvas.width() - 24.0, 14.0),
                       meta, self._f(9.5), theme.TEXT3, elide=True)
            self._paint_map_graph(p, canvas, origin)

        self._paint_map_feed(p, rects["map_feed"], board)

        chats_header = rects["map_chats_header"]
        if self._map_panel == "agents":
            subagents = board.get("subagents") or []
            self._text(p, chats_header, f"{t('Subagenti')} {len(subagents)}" if subagents
                       else t("Subagenti"), self._f(11, 500), theme.TEXT3)
            chip = QRectF(chats_header.right() - 80.0, chats_header.top() + 1.0, 80.0, 22.0)
            if chip.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(chip, 7.0, 7.0)
            self._text(p, chip, "\u2039 " + t("Chat"), self._f(9.5, 500), theme.TEXT3,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._buttons.append((chip.translated(origin), "mappanel:chats"))
            self._paint_map_subagents(p, rects["map_chats"], mouse)
        else:
            self._text(p, chats_header, t("Chat"), self._f(11, 500), theme.TEXT3)
            chip = QRectF(chats_header.right() - 96.0, chats_header.top() + 1.0, 96.0, 22.0)
            if chip.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(chip, 7.0, 7.0)
            source_label = MAP_SOURCE_LABELS.get(self._map_source, "Tutte")
            self._text(p, chip, t(source_label) + "  \u203a", self._f(9.5, 500),
                       theme.ACCENT if self._map_source else theme.TEXT3,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._buttons.append((chip.translated(origin), "mapsource:next"))
            self._paint_map_chats(p, rects["map_chats"], mouse, origin)

    def _paint_map_graph(self, p: QPainter, rect: QRectF, origin: QPointF) -> None:
        board = self.hub.workmap or {}
        stations = board.get("stations") or []
        center, positions = self._map_positions(rect)
        now = time.monotonic()

        p.save()
        p.setClipRect(rect.adjusted(1, 1, -1, -1))

        for station in stations:
            pos = positions.get(station.get("id"))
            if pos is None:
                continue
            count = int(station.get("count") or 0)
            pen = QPen(theme.alpha(theme.TEXT3, 38 + min(count, 10) * 5),
                       0.7 + min(count, 8) * 0.18, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawLine(center, pos)

        route = [sid for sid in (board.get("route") or []) if sid in positions]
        for index in range(len(route) - 1):
            a = positions.get(route[index])
            b = positions.get(route[index + 1])
            if a is None or b is None:
                continue
            pen = QPen(theme.alpha(theme.ACCENT, 35 + index * 32), 1.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(a, b)

        for station in stations:
            pos = positions.get(station.get("id"))
            if pos is None:
                continue
            count = int(station.get("count") or 0)
            errors = int(station.get("errors") or 0)
            active = bool(station.get("active"))
            color = theme.ACCENT if active else (theme.TEXT2 if count else theme.TEXT3)
            if active:
                glow = 17.0 + 2.0 * math.sin(now * 4.0)
                p.setPen(QPen(theme.alpha(theme.ACCENT, 80), 1.2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(pos, glow, glow)
            p.setPen(QPen(theme.alpha(color, 150 if active else 80), 1.1))
            p.setBrush(theme.alpha(color, 30 if active else (12 if count else 4)))
            p.drawEllipse(pos, 13.0, 13.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.alpha(color, 200))
            p.drawEllipse(pos, 2.4, 2.4)

            angle = math.atan2(pos.y() - center.y(), pos.x() - center.x())
            lx = pos.x() + math.cos(angle) * 25.0
            ly = pos.y() + math.sin(angle) * 25.0
            text = station.get("label") or ""
            if count:
                text = f"{text} {count}"
            label_color = theme.TEXT if active else (theme.TEXT2 if count else theme.TEXT3)
            self._text(p, QRectF(lx - 42.0, ly - 8.0, 84.0, 16.0), text,
                       self._f(9.5, 500 if active else 400), label_color,
                       align=Qt.AlignmentFlag.AlignCenter)
            if errors:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.RED)
                p.drawEllipse(QPointF(pos.x() + 10.0, pos.y() - 10.0), 4.2, 4.2)
            if station.get("id") == "agents":
                hit = QRectF(pos.x() - 40.0, pos.y() - 22.0, 80.0, 62.0)
                self._row_hits.append((hit.translated(origin), "mappanel:agents"))

        context = board.get("context") or {}
        pct = context.get("percent")
        p.setPen(QPen(theme.alpha(theme.ACCENT, 90), 1.2))
        p.setBrush(theme.alpha(theme.BG_MID, 238))
        p.drawEllipse(center, 30.0, 30.0)
        ring = QRectF(center.x() - 36.0, center.y() - 36.0, 72.0, 72.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(theme.TRACK, 2.2))
        p.drawEllipse(ring)
        if pct is not None:
            value = max(0.0, min(100.0, float(pct)))
            ring_color = theme.GREEN if value < 70.0 else (theme.ACCENT if value < 90.0 else theme.RED)
            pen = QPen(ring_color, 2.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(ring, 90 * 16, int(-max(1.0, value / 100.0 * 360.0) * 16))
            self._text(p, QRectF(center.x() - 28.0, center.y() - 12.0, 56.0, 20.0),
                       f"{value:.0f}%", self._f(13, 600), theme.TEXT,
                       align=Qt.AlignmentFlag.AlignCenter)
            tokens = int(context.get("tokens") or 0)
            if tokens:
                amount = f"{tokens / 1000:.0f}k" if tokens < 1_000_000 else f"{tokens / 1_000_000:.1f}M"
                self._text(p, QRectF(center.x() - 26.0, center.y() + 7.0, 52.0, 13.0),
                           amount, self._f(7.5), theme.TEXT3,
                           align=Qt.AlignmentFlag.AlignCenter)
        else:
            self._text(p, QRectF(center.x() - 28.0, center.y() - 8.0, 56.0, 16.0),
                       "OPENCODE", self._f(8, 600), theme.TEXT2,
                       align=Qt.AlignmentFlag.AlignCenter)

        for pulse in list(self._map_pulses):
            elapsed = now - float(pulse.get("t0") or now)
            if elapsed > 0.6:
                self._map_pulses.remove(pulse)
                continue
            pos = positions.get(pulse.get("station"))
            if pos is None:
                continue
            t = max(0.0, min(1.0, elapsed / 0.6))
            travel = 1.0 - t if pulse.get("back") else t
            x = center.x() + (pos.x() - center.x()) * travel
            y = center.y() + (pos.y() - center.y()) * travel
            color = theme.RED if pulse.get("err") else theme.ACCENT
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.alpha(color, 50))
            p.drawEllipse(QPointF(x, y), 6.0, 6.0)
            p.setBrush(color)
            p.drawEllipse(QPointF(x, y), 2.4, 2.4)

        p.restore()

    def _paint_map_feed(self, p: QPainter, rect: QRectF, board: dict) -> None:
        feed = (board or {}).get("feed") or []
        labels = {s.get("id"): s.get("label") or "" for s in ((board or {}).get("stations") or [])}
        if not feed:
            self._text(p, QRectF(rect.left() + 4.0, rect.top() + 6.0, rect.width(), 20.0),
                       t("Nessuna attivit\u00e0 recente"), self._f(10.5), theme.TEXT3)
            return
        for index, item in enumerate(feed[:4]):
            row = QRectF(rect.left(), rect.top() + index * 28.0, rect.width(), 28.0)
            if index:
                p.setPen(QPen(theme.BORDER_SOFT, 1.0))
                p.drawLine(QPointF(row.left() + 4.0, row.top()),
                           QPointF(row.right() - 4.0, row.top()))
            status = item.get("status")
            color = theme.RED if status == "error" else (
                theme.ACCENT if status == "running" else theme.TEXT3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawEllipse(QPointF(row.left() + 8.0, row.center().y()), 3.0, 3.0)
            self._text(p, QRectF(row.left() + 18.0, row.top(), 64.0, row.height()),
                       labels.get(item.get("station")) or "", self._f(10), theme.TEXT3)
            took = self._short_elapsed(item.get("elapsed_s"))
            right = 52.0 if took else 0.0
            self._text(p, QRectF(row.left() + 84.0, row.top(),
                                 row.width() - 84.0 - right - 4.0, row.height()),
                       item.get("label") or "", self._f(11),
                       theme.TEXT if status == "running" else theme.TEXT2, elide=True)
            if took:
                self._text(p, QRectF(row.right() - 52.0, row.top(), 52.0, row.height()),
                           took, self._f(10), theme.TEXT3,
                           align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _paint_map_subagents(self, p: QPainter, rect: QRectF, mouse: QPointF) -> None:
        board = self.hub.workmap or {}
        subagents = board.get("subagents") or []
        if not subagents:
            self._text(p, QRectF(rect.left(), rect.top() + 8.0, rect.width(), 22.0),
                       t("Nessun subagente"), self._f(11), theme.TEXT3)
            return
        now_ms = int(board.get("now_ms") or time.time() * 1000)
        for index, item in enumerate(subagents[:9]):
            row = QRectF(rect.left(), rect.top() + index * 40.0, rect.width(), 40.0)
            if row.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(row.adjusted(-4, 1, 4, -1), 8.0, 8.0)
            status = item.get("status")
            color = (theme.RED if status == "error" else
                     theme.GREEN if status == "running" else theme.TEXT3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawEllipse(QPointF(row.left() + 8.0, row.center().y()), 3.2, 3.2)

            right_w = 54.0
            title = item.get("title") or item.get("agent") or t("Subagente")
            self._text(p, QRectF(row.left() + 20.0, row.top() + 4.0,
                                 row.width() - 20.0 - right_w, 17.0),
                       title, self._f(11.5, 500),
                       theme.TEXT if status == "running" else theme.TEXT2, elide=True)
            activity = item.get("activity") or ""
            agent = item.get("agent") or "subagent"
            if activity and activity != title:
                detail = f"{agent} \u00b7 {activity}"
            else:
                detail = agent
            self._text(p, QRectF(row.left() + 20.0, row.top() + 21.0,
                                 row.width() - 20.0 - right_w, 14.0),
                       detail, self._f(10), theme.TEXT3, elide=True)

            elapsed = item.get("elapsed_s")
            if status == "running" and elapsed is not None:
                stamp = theme.format_elapsed(float(elapsed))
            else:
                updated = int(item.get("updated_ms") or 0)
                age = max(0, int((now_ms - updated) / 1000))
                stamp = (t("ora") if age < 60 else f"{age // 60}m" if age < 3600
                         else f"{age // 3600}h" if age < 86400
                         else f"{age // 86400}{t('g')}")
            if stamp:
                self._text(p, QRectF(row.right() - 52.0, row.top(), 52.0, row.height()),
                           stamp, self._f(10), theme.TEXT3,
                           align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if len(subagents) > 9:
            row = QRectF(rect.left(), rect.top() + 9 * 40.0, rect.width(), 40.0)
            self._text(p, QRectF(row.left() + 20.0, row.top(), row.width() - 20.0, row.height()),
                       f"+{len(subagents) - 9} " + t("altri subagenti"),
                       self._f(10), theme.TEXT3)

    def _paint_map_chats(self, p: QPainter, rect: QRectF, mouse: QPointF,
                          origin: QPointF) -> None:
        sessions = [
            item for item in (self.hub.workmap_sessions or [])
            if not self._map_source or item.get("source") == self._map_source
        ]
        chosen = self.hub.workmap_session or ""

        def draw_row(row: QRectF, title: str, subtitle: str, active: bool,
                     selected: bool, sid: str) -> None:
            if selected:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.alpha(theme.ACCENT, 16))
                p.drawRoundedRect(row.adjusted(-4, 1, 4, -1), 8.0, 8.0)
                p.setBrush(theme.ACCENT)
                p.drawRoundedRect(QRectF(row.left() - 4.0, row.top() + 6.0, 2.0,
                                         row.height() - 12.0), 1.0, 1.0)
            elif row.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(row.adjusted(-4, 1, 4, -1), 8.0, 8.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.GREEN if active else theme.TEXT3)
            p.drawEllipse(QPointF(row.left() + 8.0, row.center().y()), 3.0, 3.0)
            self._text(p, QRectF(row.left() + 20.0, row.top() + 4.0,
                                 row.width() - 24.0, 17.0),
                       title, self._f(11.5, 500 if selected else 400),
                       theme.TEXT if selected or active else theme.TEXT2, elide=True)
            self._text(p, QRectF(row.left() + 20.0, row.top() + 21.0,
                                 row.width() - 24.0, 14.0),
                       subtitle, self._f(10), theme.TEXT3, elide=True)
            self._row_hits.append((row.translated(origin), f"mapsel:{sid}"))

        draw_row(QRectF(rect.left(), rect.top(), rect.width(), 40.0),
                 t("Automatica"), t("segue l'ultima chat attiva"),
                 not chosen, not chosen, "auto")
        y = rect.top() + 40.0
        for session in sessions[:9]:
            project = session.get("project") or t("sessione")
            source = MAP_SOURCE_LABELS.get(session.get("source"), "")
            relative = session.get("relative") or ""
            parts = [part for part in (source, project, relative) if part]
            subtitle = " \u00b7 ".join(parts)
            draw_row(QRectF(rect.left(), y, rect.width(), 40.0),
                     session.get("title") or t("Sessione"), subtitle,
                     bool(session.get("active")), chosen == session.get("id"),
                     session.get("id") or "")
            y += 40.0
        if not sessions:
            self._text(p, QRectF(rect.left(), rect.top() + 46.0, rect.width(), 20.0),
                       t("Nessuna chat OpenCode"), self._f(11), theme.TEXT3)

    def _paint_opencode_rows(self, p: QPainter, rect: QRectF,
                             rows: list[tuple[str, float, bool]]) -> None:
        for i, (label, pct, limited) in enumerate(rows):
            row = QRectF(rect.left(), rect.top() + i * 26.0, rect.width(), 26.0)
            pct = max(0.0, min(100.0, float(pct)))
            color = theme.RED if (limited or pct >= 90.0) else theme.ACCENT
            self._text(p, QRectF(row.left(), row.top(), 80.0, 26.0), label,
                       self._f(11), theme.TEXT2)
            bar = QRectF(row.left() + 84.0, row.center().y() - 1.5,
                         max(10.0, row.width() - 84.0 - 46.0), 3.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.TRACK)
            p.drawRoundedRect(bar, 1.5, 1.5)
            if pct > 0.0:
                p.setBrush(color)
                p.drawRoundedRect(QRectF(bar.left(), bar.top(),
                                         max(2.0, bar.width() * pct / 100.0), 3.0), 1.5, 1.5)
            self._text(p, QRectF(row.right() - 42.0, row.top(), 42.0, 26.0),
                       f"{pct:.0f}%", self._f(11, 500),
                       theme.RED if pct >= 90.0 else theme.TEXT,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _quota_reset_label(self, value) -> str:
        try:
            reset_at = float(value)
        except (TypeError, ValueError):
            return ""
        if reset_at <= 0:
            return ""
        try:
            moment = datetime.datetime.fromtimestamp(reset_at)
        except (OSError, OverflowError, ValueError):
            return ""
        today = datetime.datetime.now().date()
        clock = moment.strftime("%H:%M")
        if moment.date() == today:
            return f"{t('reset')} {clock}"
        return f"{t('reset')} {moment.day}/{moment.month} {clock}"

    def _paint_quota_rows(self, p: QPainter, rect: QRectF, items: list[dict]) -> None:
        colors = {"ok": theme.GREEN, "warn": theme.ACCENT, "crit": theme.RED}
        for index, item in enumerate(items):
            row = QRectF(rect.left(), rect.top() + index * 26.0, rect.width(), 26.0)
            tone = item.get("tone") if item.get("tone") in colors else "ok"
            color = colors[tone]
            provider = str(item.get("provider") or "")
            label = str(item.get("label") or "")
            name = f"{provider} \u00b7 {label}".strip(" \u00b7")
            self._text(p, QRectF(row.left(), row.top(), max(10.0, row.width() - 56.0), 13.0),
                       name, self._f(10, 500), theme.TEXT2, elide=True)
            try:
                pct = float(item.get("percent")) if item.get("percent") is not None else None
            except (TypeError, ValueError):
                pct = None
            detail = str(item.get("detail") or "")
            reset = self._quota_reset_label(item.get("reset_at"))
            reset_w = 112.0 if reset else 0.0
            detail_rect = QRectF(row.left(), row.top() + 11.0,
                                 max(10.0, row.width() - reset_w), 12.0)
            if pct is not None:
                pct = max(0.0, min(100.0, pct))
                self._text(p, QRectF(row.right() - 48.0, row.top(), 48.0, 13.0),
                           f"{pct:.0f}%", self._f(10, 600), color,
                           align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._text(p, detail_rect, detail, self._f(10), theme.TEXT3, elide=True)
            if reset:
                self._text(p, QRectF(row.right() - reset_w, row.top() + 11.0,
                                     reset_w, 12.0),
                           reset, self._f(10), theme.TEXT3, elide=True,
                           align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if pct is not None:
                bar = QRectF(row.left(), row.top() + 24.0, row.width(), 2.0)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.TRACK)
                p.drawRoundedRect(bar, 1.0, 1.0)
                if pct > 0.0:
                    p.setBrush(color)
                    p.drawRoundedRect(QRectF(bar.left(), bar.top(),
                                             max(2.0, bar.width() * pct / 100.0), 2.0),
                                      1.0, 1.0)

    def _paint_system_cells(self, p: QPainter, rect: QRectF, info: dict) -> None:
        gap = 10.0
        cell_w = max(40.0, (rect.width() - 2.0 * gap) / 3.0)
        used = int(info.get("ram_used") or 0)
        total = int(info.get("ram_total") or 0)
        ram_value = f"{float(info.get('ram') or 0):.0f}%"
        if total > 0:
            ram_value += f" \u00b7 {used / float(2 ** 30):.1f}/{total / float(2 ** 30):.0f} GB"
        gpu = info.get("gpu")
        cells = [
            ("CPU", float(info.get("cpu") or 0.0), info.get("cpu_temp"), None),
            ("GPU", float(gpu) if gpu is not None else None, info.get("gpu_temp"), None),
            ("RAM", float(info.get("ram") or 0.0), None, ram_value),
        ]
        for index, (label, pct, temp, override) in enumerate(cells):
            x = rect.left() + index * (cell_w + gap)
            self._text(p, QRectF(x, rect.top(), cell_w, 12.0), label,
                       self._f(10, 500), theme.TEXT3)
            value_pct = 0.0 if pct is None else max(0.0, min(100.0, float(pct)))
            hot = value_pct >= 90.0 or (temp is not None and float(temp) >= 90.0)
            if pct is None:
                value = "\u2014"
            elif override is not None:
                value = override
            else:
                value = f"{value_pct:.0f}%"
                if temp is not None:
                    value += f" \u00b7 {float(temp):.0f}\u00b0"
            self._text(p, QRectF(x, rect.top() + 12.0, cell_w, 18.0), value,
                       self._f(10, 600), theme.RED if hot else theme.TEXT, elide=True)
            bar = QRectF(x, rect.bottom() - 5.0, cell_w, 3.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.TRACK)
            p.drawRoundedRect(bar, 1.5, 1.5)
            if value_pct > 0.0:
                p.setBrush(theme.RED if hot else theme.ACCENT)
                p.drawRoundedRect(QRectF(bar.left(), bar.top(),
                                         max(2.0, bar.width() * value_pct / 100.0), 3.0),
                                  1.5, 1.5)

    def _paint_bluetooth_rows(self, p: QPainter, rect: QRectF, items: list[dict],
                              origin: QPointF, mouse: QPointF) -> None:
        for i, item in enumerate(items):
            row = QRectF(rect.left(), rect.top() + i * 40.0, rect.width(), 40.0)
            if row.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(row.adjusted(-8, 1, 8, -1), 8.0, 8.0)
            connected = bool(item.get("connected"))
            icon = QRectF(row.left(), row.top() + 8.0, 24.0, 24.0)
            p.setPen(QPen(theme.BORDER, 1.0))
            p.setBrush(theme.alpha(theme.TEXT, 10))
            p.drawRoundedRect(icon, 6.0, 6.0)
            icons.bluetooth(p, icon.adjusted(6, 6, -6, -6),
                            theme.TEXT2 if connected else theme.TEXT3, 1.4)
            if connected:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.GREEN)
                p.drawEllipse(QPointF(icon.right() - 3.5, icon.top() + 3.5), 2.4, 2.4)

            right_w = 76.0
            tw = row.width() - 32.0 - right_w
            self._text(p, QRectF(row.left() + 32.0, row.top() + 1.0, tw, 16),
                       item.get("name") or t("Dispositivo"), self._f(12, 500),
                       theme.TEXT if connected else theme.TEXT2, elide=True)
            self._text(p, QRectF(row.left() + 32.0, row.top() + 17.0, tw, 14),
                       item.get("category") or t("Bluetooth"), self._f(11),
                       theme.TEXT3, elide=True)
            status = t("Connesso") if connected else t("Non connesso")
            color = theme.alpha(theme.GREEN, 230) if connected else theme.TEXT3
            self._text(p, QRectF(row.right() - right_w, row.top() + 1.0, right_w, 16),
                       status, self._f(10, 500), color,
                       align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._row_hits.append((row.translated(origin), "settings:bluetooth"))

    def _paint_file_header(self, p: QPainter, rect: QRectF, count: int,
                           origin: QPointF, mouse: QPointF) -> None:
        self._text(p, rect, t("File"), self._f(11, 500), theme.TEXT3)
        plus_r = QRectF(rect.right() - 24.0, rect.top(), 24.0, 24.0)
        hover = plus_r.contains(mouse)
        icons.plus(p, plus_r.adjusted(5, 5, -5, -5),
                   theme.TEXT if hover else theme.TEXT3, 1.4)
        self._buttons.append((plus_r.translated(origin), "add_files"))
        self._text(p, QRectF(rect.right() - 64.0, rect.top(), 36.0, 24.0), str(count),
                   self._f(11, 500), theme.TEXT3,
                   align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _paint_file_rows(self, p: QPainter, rect: QRectF, items: list[dict],
                         origin: QPointF, mouse: QPointF) -> None:
        for i, item in enumerate(items):
            row = QRectF(rect.left(), rect.top() + i * 40.0, rect.width(), 40.0)
            if row.contains(mouse):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.ROW_HOVER)
                p.drawRoundedRect(row.adjusted(-8, 1, 8, -1), 8.0, 8.0)
            icon = QRectF(row.left(), row.top() + 8.0, 24.0, 24.0)
            p.setPen(QPen(theme.BORDER, 1.0))
            p.setBrush(theme.alpha(theme.TEXT, 10))
            p.drawRoundedRect(icon, 6.0, 6.0)
            exists = bool(item.get("exists"))
            color = theme.TEXT2 if exists else theme.TEXT3
            if item.get("is_dir"):
                icons.folder_icon(p, icon.adjusted(6, 6, -6, -6), color, 1.3)
            else:
                icons.file_icon(p, icon.adjusted(6, 6, -6, -6), color, 1.3)

            can_convert = bool(exists and self.hub.can_convert(item["path"]))
            converting = self.hub.conversions.get(item["path"]) if exists else None
            tw = row.width() - 32.0 - (60.0 if can_convert else 32.0)
            self._text(p, QRectF(row.left() + 32.0, row.top() + 1.0, tw, 16),
                       item.get("name") or t("File"), self._f(12, 500),
                       theme.TEXT if exists else theme.TEXT3, elide=True)
            if not exists:
                meta = t("Non trovato")
            elif converting:
                meta = f"{t('Conversione in')} {converting.upper()}\u2026"
            elif item.get("is_dir"):
                meta = t("Cartella")
            else:
                meta = f"{item.get('ext') or 'File'} \u00b7 {theme.format_bytes(item.get('size'))}"
            self._text(p, QRectF(row.left() + 32.0, row.top() + 17.0, tw, 14),
                       meta, self._f(11), theme.TEXT3, elide=True)

            if can_convert:
                cv = QRectF(row.right() - 52.0, row.top() + 8.0, 24.0, 24.0)
                icons.convert(p, cv.adjusted(5, 5, -5, -5),
                              theme.TEXT if cv.contains(mouse) else theme.TEXT3, 1.3)
                self._buttons.append((cv.translated(origin), f"convert:{item['path']}"))

            rm = QRectF(row.right() - 24.0, row.top() + 8.0, 24.0, 24.0)
            icons.close(p, rm.adjusted(5, 5, -5, -5),
                        theme.TEXT if rm.contains(mouse) else theme.TEXT3, 1.3)
            self._buttons.append((rm.translated(origin), f"remove_file:{item['path']}"))
            if exists:
                self._row_hits.append((row.translated(origin), f"open_file:{item['path']}"))

    def _paint_drop(self, p: QPainter, rect: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        r = max(2.0, self._radius() - 4.0)
        p.drawRoundedRect(rect.adjusted(4, 4, -4, -4), r, r)

        pen = QPen(theme.alpha(theme.ACCENT, 150), 1.5)
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashPattern([4.0, 4.0])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        r = max(2.0, self._radius() - 7.0)
        p.drawRoundedRect(rect.adjusted(7, 7, -7, -7), r, r)

        cx = rect.center().x()
        icons.file_icon(p, QRectF(cx - 15.0, rect.top() + 24.0, 30.0, 30.0),
                        theme.ACCENT, 1.6)
        icons.plus(p, QRectF(cx + 7.0, rect.top() + 43.0, 12.0, 12.0),
                   theme.ACCENT, 1.5)
        self._text(p, QRectF(rect.left(), rect.top() + 60.0, rect.width(), 20.0),
                   t("Rilascia per aggiungere"), self._f(13, 500), theme.TEXT,
                   align=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        self._text(p, QRectF(rect.left(), rect.top() + 82.0, rect.width(), 16.0),
                   t("File e cartelle"), self._f(11), theme.TEXT2,
                   align=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

    def _paint_empty(self, p: QPainter, rect: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.alpha(theme.TEXT3, 170))
        p.drawEllipse(QPointF(rect.center().x(), rect.top() + 14.0), 3.0, 3.0)
        self._text(p, QRectF(rect.left(), rect.top() + 28.0, rect.width(), 18),
                   t("Nessuna attivit\u00e0 in corso"), self._f(12), theme.TEXT2,
                   align=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        self._text(p, QRectF(rect.left(), rect.top() + 48.0, rect.width(), 16),
                   t("Trascina qui i file"), self._f(11), theme.TEXT3,
                   align=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

    # ------------------------------------------------------------- helpers
    def _f(self, px: float, weight: int = 400, spacing: float = 0.0) -> QFont:
        key = (round(px, 1), int(weight), round(spacing, 1))
        f = self._fonts.get(key)
        if f is None:
            f = theme.font(px, weight, spacing)
            self._fonts[key] = f
        return f

    def _metrics_for(self, font: QFont) -> QFontMetrics:
        key = (font.pixelSize(), int(font.weight()), font.letterSpacing())
        fm = self._metrics.get(key)
        if fm is None:
            fm = QFontMetrics(font)
            self._metrics[key] = fm
        return fm

    def _text(self, p: QPainter, rect: QRectF, text: str, font: QFont, color: QColor,
              align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
              elide: bool = False) -> None:
        if not text:
            return
        p.setFont(font)
        p.setPen(color)
        if elide:
            fm = self._metrics_for(font)
            text = fm.elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(rect.width())))
        p.drawText(rect, int(align), text)

    @staticmethod
    def _source_label(media: dict) -> str:
        app = (media.get("app") or "").lower()
        if "spotify" in app:
            return "Spotify"
        if "msedge" in app or "edge" in app:
            return "Edge"
        if "chrome" in app:
            return "Chrome"
        if "firefox" in app:
            return "Firefox"
        if "vlc" in app:
            return "VLC"
        if "zune" in app or "mediaplayer" in app:
            return "Media Player"
        name = (media.get("app") or "").split("!")[0]
        return name.split(".")[0] if name else ""

    def _art_for(self, media: dict):
        key = f"{media.get('title') or ''}|{media.get('artist') or ''}"
        return self._art.get(media.get("thumb"), key)

    def _art_accent(self, media: dict) -> QColor:
        return self._art_for(media)[1]

    def _draw_art(self, p: QPainter, rect: QRectF, media: dict, radius: float) -> None:
        pm, _accent = self._art_for(media)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        p.save()
        p.setClipPath(path)
        p.drawPixmap(rect, pm, QRectF(pm.rect()))
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5),
                          max(1.0, radius - 0.5), max(1.0, radius - 0.5))

    def _media_progress(self) -> float:
        media = self.hub.media
        if not media:
            return 0.0
        dur = float(media.get("durationSec") or 0.0)
        if dur <= 0:
            return 0.0
        return max(0.0, min(1.0, self.hub.position_now() / dur))

    def _draw_progress_line(self, p: QPainter, rect: QRectF, progress: float | None,
                            accent: QColor) -> None:
        x = rect.left() + 8.0
        w = max(1.0, rect.width() - 16.0)
        y = rect.bottom() - 4.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.TRACK)
        p.drawRoundedRect(QRectF(x, y, w, 2.0), 1.0, 1.0)
        if progress and progress > 0:
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(x, y, max(2.0, w * progress), 2.0), 1.0, 1.0)

    def _draw_ring(self, p: QPainter, rect: QRectF, progress: float | None,
                   accent: QColor, width: float) -> None:
        p.save()
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(theme.TRACK, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawEllipse(rect.adjusted(width / 2, width / 2, -width / 2, -width / 2))
        if progress is not None:
            pen = QPen(accent, width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            span = max(1.0, min(1.0, float(progress))) * 360.0
            p.drawArc(rect.adjusted(width / 2, width / 2, -width / 2, -width / 2),
                      90 * 16, int(-span * 16))
        else:
            angle = (time.monotonic() * 220.0) % 360.0
            pen = QPen(accent, width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(rect.adjusted(width / 2, width / 2, -width / 2, -width / 2),
                      int(angle * 16), int(80 * 16))
        p.restore()

    def _draw_agent_icon(self, p: QPainter, rect: QRectF) -> None:
        radius = 8.0
        p.setPen(QPen(theme.BORDER, 1.0))
        p.setBrush(theme.alpha(theme.TEXT, 12))
        p.drawRoundedRect(rect, radius, radius)
        icons.prompt(p, rect.adjusted(6, 6, -6, -6), theme.TEXT2, 1.4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.ACCENT)
        p.drawEllipse(QPointF(rect.right() - 3.5, rect.top() + 3.5), 2.4, 2.4)

    # ------------------------------------------------------------- events
    def _expand_from_hover(self) -> None:
        if (self._focus_mode or self._notification is not None
                or not self._hover or self._expanded
                or self._recordwall_view):
            return
        if not self._ongoing_items():
            return
        self._icons_only = True
        self.update()

    def _collapse_from_leave(self) -> None:
        if self._pinned or self._hover or self._drag_out:
            return
        self._expanded = False
        self._icons_only = False
        self.update()

    def hideEvent(self, event) -> None:
        if self._convert_wheel is not None:
            wheel = self._convert_wheel
            self._convert_wheel = None
            wheel.close()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._recordwall_view:
            QTimer.singleShot(0, self._raise_recordwall)

    def event(self, event):
        if (event.type() == QEvent.Type.WindowDeactivate
                and self._recordwall_view
                and QApplication.activePopupWidget() is None):
            controller = self._recordwall_controller
            if (controller is not None
                    and getattr(controller, "_spotify_flow", None) is not None):
                return super().event(event)
            self._dismiss_outside()
        return super().event(event)

    def _raise_recordwall(self) -> None:
        if not self._recordwall_view:
            return
        if self.height() != RECORDWALL_H:
            self.setFixedSize(WINDOW_W, RECORDWALL_H)
        if self._recordwall_controller is not None:
            self._recordwall_controller.setGeometry(
                20, RECORDWALL_TOP, 1360, 580)
            self._recordwall_controller.show()
            self._recordwall_controller.raise_()

    def enterEvent(self, event) -> None:
        self._cancel_auto_hide()
        self._hover = True
        self._last_touch = time.monotonic()
        self._peek_until = 0.0
        self._leave_timer.stop()
        if (not self._focus_mode and not self._expanded
                and self._notification is None):
            self._hover_timer.start(int(self.cfg.get("hover_expand_ms", 160)))
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._hover_timer.stop()
        if (self._expanded or self._icons_only) and not self._pinned:
            self._leave_timer.start(int(self.cfg.get("hover_collapse_ms", 480)))
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._file_drag is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            delta = event.globalPosition() - self._file_drag["start"]
            if abs(delta.x()) + abs(delta.y()) >= QApplication.startDragDistance():
                self._start_file_drag()
                return
        if self._focus_mode:
            self._mouse = event.position()
            self._last_touch = time.monotonic()
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            super().mouseMoveEvent(event)
            return
        self._mouse = event.position()
        self._last_touch = time.monotonic()
        cursor = Qt.CursorShape.ArrowCursor
        if self._expanded:
            for r, _ in self._buttons:
                if r.contains(self._mouse):
                    cursor = Qt.CursorShape.PointingHandCursor
                    break
            if cursor == Qt.CursorShape.ArrowCursor:
                for r, action in self._row_hits:
                    if r.contains(self._mouse):
                        cursor = (Qt.CursorShape.OpenHandCursor
                                  if action.startswith("open_file:")
                                  else Qt.CursorShape.PointingHandCursor)
                        break
        elif self._pill_rect.contains(self._mouse) or self._circle_rect.contains(self._mouse):
            cursor = Qt.CursorShape.PointingHandCursor
        self.setCursor(cursor)
        self.update()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._recordwall_view:
            return
        if self._focus_mode:
            self.set_focus_mode(False)
            return
        self._cancel_auto_hide()
        self._last_touch = time.monotonic()
        self._inside_press = True
        pos = event.position()
        if self._notification is not None:
            self._notification = None
            self.update()
            return
        if not self._hit(QPointF(pos)):
            self._dismiss_outside()
            return
        if self._icons_only and not self._expanded:
            self._icons_only = False
            self._expanded = True
            self._pinned = True
            self._leave_timer.stop()
            self.update()
            return
        if self._expanded:
            for r, action in self._buttons:
                if r.contains(pos):
                    self._do(action)
                    return
            for r, action in self._row_hits:
                if r.contains(pos):
                    if action.startswith("open_file:"):
                        self._file_drag = {
                            "path": action[10:],
                            "start": event.globalPosition(),
                        }
                        return
                    self._do(action)
                    return
            self._pinned = False
            self._expanded = False
            self.update()
        else:
            self._pinned = True
            self._expanded = True
            self._leave_timer.stop()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._file_drag is not None:
            data = self._file_drag
            self._file_drag = None
            self._do("open_file:" + data.get("path", ""))
        self._inside_press = False
        super().mouseReleaseEvent(event)

    def _start_file_drag(self) -> None:
        data = self._file_drag
        self._file_drag = None
        if not data:
            return
        path = data.get("path") or ""
        item = next((f for f in self.hub.files if f.get("path") == path), None)
        if not item or not item.get("exists"):
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(path)])
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = self._file_drag_pixmap(item)
        drag.setPixmap(pm)
        drag.setHotSpot(QPoint(24, pm.height() // 2))
        self._drag_out = True
        try:
            drag.exec(Qt.DropAction.CopyAction)
        finally:
            self._drag_out = False
            self._inside_press = False
            self._last_touch = time.monotonic()
            if not self._hover and not self._pinned:
                self._leave_timer.start(int(self.cfg.get("hover_collapse_ms", 480)))

    def _file_drag_pixmap(self, item: dict) -> QPixmap:
        w, h = 236, 44
        pm = QPixmap(w, h)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        p.setPen(QPen(theme.BORDER, 1.0))
        p.setBrush(theme.alpha(theme.BG_MID, 242))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 10.0, 10.0)

        icon = QRectF(10, 10, 24, 24)
        p.setPen(QPen(theme.BORDER, 1.0))
        p.setBrush(theme.alpha(theme.TEXT, 10))
        p.drawRoundedRect(icon, 6.0, 6.0)
        if item.get("is_dir"):
            icons.folder_icon(p, icon.adjusted(6, 6, -6, -6), theme.TEXT2, 1.3)
        else:
            icons.file_icon(p, icon.adjusted(6, 6, -6, -6), theme.TEXT2, 1.3)

        tw = w - 44 - 10
        self._text(p, QRectF(44, 6, tw, 16), item.get("name") or t("File"),
                   self._f(12, 500), theme.TEXT, elide=True)
        if item.get("is_dir"):
            meta = t("Cartella")
        else:
            meta = f"{item.get('ext') or 'File'} \u00b7 {theme.format_bytes(item.get('size'))}"
        self._text(p, QRectF(44, 22, tw, 14), meta, self._f(11), theme.TEXT3, elide=True)
        p.end()
        return pm

    def _do(self, action: str) -> None:
        if action == "recordwall:toggle":
            if self._recordwall_view:
                self.close_recordwall()
            else:
                self.open_recordwall()
            return
        if action.startswith("procsort:"):
            key = action[9:]
            if key in ("cpu", "ram", "gpu", "net"):
                self._proc_sort = key
                self.update()
            return
        if action == "mappanel:agents":
            self._map_view = True
            self._map_panel = "agents"
            self._expanded = True
            self._pinned = True
            self._leave_timer.stop()
            self.update()
            return
        if action == "mappanel:chats":
            self._map_panel = "chats"
            self.update()
            return
        if action == "mapsource:next":
            index = MAP_SOURCES.index(self._map_source) if self._map_source in MAP_SOURCES else 0
            self._map_source = MAP_SOURCES[(index + 1) % len(MAP_SOURCES)]
            self.update()
            return
        if action == "map:open":
            self._map_view = True
            self._expanded = True
            self._pinned = True
            self._leave_timer.stop()
            self.update()
            return
        if action == "clipboard:open":
            self.open_clipboard()
            return
        if action == "timers:open":
            self.open_timers()
            return
        if action == "approvals:open":
            self.open_approvals()
            return
        if action.startswith("calendar_join:"):
            request_id = action[14:]
            item = next((e for e in (getattr(self.hub, "calendar", None) or [])
                         if str(e.get("id")) == request_id), None)
            if item is not None:
                self.hub.calendar_join(item)
            return
        if action == "map:close":
            self._map_view = False
            self.update()
            return
        if action.startswith("mapsel:"):
            sid = action[7:]
            if sid == "auto":
                self._map_source = ""
            self.hub.select_workmap_session("" if sid == "auto" else sid)
            self.update()
            return
        if action in ("playpause", "next", "prev"):
            if self.demo and self.hub.media:
                if action == "playpause":
                    st = self.hub.media.get("status")
                    self.hub.media["status"] = "Paused" if st == "Playing" else "Playing"
                self.update()
                return
            if self.hub.media_provider:
                self.hub.media_provider.action(action)
            return
        if action == "add_files":
            self.add_files_dialog()
            return
        if action.startswith("open_file:"):
            self._open_path(action[10:], select=False)
            return
        if action.startswith("remove_file:"):
            self.hub.shelf.remove(action[12:])
            return
        if action.startswith("convert:"):
            self._open_convert_wheel(action[8:])
            return
        if action == "settings:bluetooth":
            if platform.IS_WINDOWS:
                try:
                    os.startfile("ms-settings:bluetooth")
                except Exception:
                    pass
            else:
                for command in (["gnome-control-center", "bluetooth"], ["blueman-manager"]):
                    try:
                        subprocess.Popen(
                            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        break
                    except Exception:
                        continue
            return
        if action.startswith("open:"):
            self._open_path(action[5:], select=True)
            return
        if action.startswith("dir:"):
            self._open_path(action[4:], select=False)

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        toggle = menu.addAction(t("Mostra / Nascondi"))
        toggle.triggered.connect(
            lambda: self.hide_by_user() if self.isVisible() else self.reveal()
        )
        if self.cfg.get("show_clipboard", False):
            menu.addAction(t("Appunti")).triggered.connect(self.open_clipboard)
        if self.cfg.get("show_timers", True):
            menu.addAction(t("Timer\u2026")).triggered.connect(self.open_timers)
        if self.cfg.get("show_notifications", True):
            menu.addAction(t("Notifiche\u2026")).triggered.connect(self.open_notifications)
        if self.cfg.get("show_approvals", True):
            count = self.hub.approvals_count()
            label = (f"{t('Approvazioni')} ({count})\u2026" if count
                     else t("Approvazioni\u2026"))
            menu.addAction(label).triggered.connect(
                lambda: self.open_approvals())
        menu.addSeparator()
        menu.addAction(t("Screenshot")).triggered.connect(
            self.screenshot_requested.emit)
        record_label = (t("Ferma registrazione") if capture.recording()
                        else t("Registra schermo"))
        menu.addAction(record_label).triggered.connect(self.record_requested.emit)
        menu.addAction(t("Telefono\u2026")).triggered.connect(
            self.phone_requested.emit)
        menu.addAction(t("Record Wall\u2026")).triggered.connect(
            self.recordwall_requested.emit)
        menu.addAction(t("Comandi\u2026")).triggered.connect(
            self.commands_requested.emit)
        menu.addSeparator()
        quit_action = menu.addAction(t("Esci"))
        quit_action.triggered.connect(QApplication.quit)
        menu.exec(event.globalPos())

    def _dialog_enter(self) -> None:
        self._dialog_depth += 1
        self._dialog_open = True

    def _dialog_leave(self) -> None:
        self._dialog_depth = max(0, self._dialog_depth - 1)
        self._dialog_open = self._dialog_depth > 0

    def open_clipboard(self) -> None:
        from .clipboard import ClipboardDialog

        self._cancel_auto_hide()
        self._dialog_enter()
        try:
            ClipboardDialog(self.hub, self).exec()
        finally:
            self._dialog_leave()
            self._inside_press = False
            self._last_touch = time.monotonic()

    def open_recordwall(self) -> None:
        """Show the full Record Wall panel inside the island."""
        from .recordwall import RecordWallDialog

        self._cancel_auto_hide()
        self._map_view = False
        self._recordwall_close_timer.stop()
        self._recordwall_close_active = False
        self._recordwall_close_outside = False
        if self._recordwall_controller is None:
            self._recordwall_controller = RecordWallDialog(self, embedded=True)
            self._recordwall_controller.hide()
            self._recordwall_controller.closed.connect(self.close_recordwall)
        self._recordwall_view = True
        self._expanded = False
        self._icons_only = False
        self._pinned = True
        self._leave_timer.stop()
        was_visible = self.isVisible()
        self.setFixedSize(WINDOW_W, RECORDWALL_H)
        if self.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus:
            self.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, False)
            if was_visible:
                self.show()
        self._recordwall_controller.setGeometry(
            20, RECORDWALL_TOP, 1360, 580)
        self._recordwall_controller.show()
        self._recordwall_controller.setVisible(True)
        self._recordwall_controller.raise_()
        self.activateWindow()
        self._recordwall_controller.view.setFocus()
        self._update_input_mask(*self._rects())
        self.update()

    def close_recordwall(self) -> None:
        """Animate the Record Wall down and return to the normal island."""
        if self._recordwall_close_active:
            return
        if not self._recordwall_view and self._recordwall_controller is None:
            return
        self._recordwall_view = False
        controller = self._recordwall_controller
        if controller is None or not controller.isVisible():
            self.setFixedSize(WINDOW_W, WINDOW_H)
            self._recordwall_close_outside = False
            self._expanded = False
            self._pinned = False
            self.update()
            return
        try:
            controller.stop_playback()
        except Exception:
            pass
        self._expanded = False
        self._icons_only = False
        self._pinned = False
        self._leave_timer.stop()
        self._recordwall_close_from_h = float(self.height())
        self._recordwall_close_from_y = float(controller.y())
        self._recordwall_close_start = time.monotonic()
        self._recordwall_close_active = True
        self._recordwall_close_timer.start()
        self.update()

    def _recordwall_close_tick(self) -> None:
        controller = self._recordwall_controller
        if controller is None:
            self._recordwall_close_timer.stop()
            self._recordwall_close_active = False
            return
        progress = min(1.0, (time.monotonic() - self._recordwall_close_start)
                       / 0.26)
        eased = 1.0 - (1.0 - progress) ** 3
        height = int(round(self._recordwall_close_from_h
                           + (WINDOW_H - self._recordwall_close_from_h) * eased))
        y = int(round(self._recordwall_close_from_y
                      + (WINDOW_H + 30 - self._recordwall_close_from_y) * eased))
        self.setFixedSize(WINDOW_W, max(WINDOW_H, height))
        controller.move(20, y)
        if progress < 1.0:
            self.update()
            return
        self._recordwall_close_timer.stop()
        self._recordwall_close_active = False
        controller.hide()
        self.setFixedSize(WINDOW_W, WINDOW_H)
        was_visible = self.isVisible()
        if not (self.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus):
            self.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
            if was_visible:
                self.show()
        if self._recordwall_close_outside:
            self._recordwall_close_outside = False
            if was_visible:
                self.setWindowOpacity(1.0)
                self._fade_out()
        self.update()

    def open_timers(self) -> None:
        from .timers import TimersDialog

        self._cancel_auto_hide()
        self._dialog_enter()
        try:
            TimersDialog(self.hub, self).exec()
        finally:
            self._dialog_leave()
            self._inside_press = False
            self._last_touch = time.monotonic()

    def open_notifications(self) -> None:
        from .notifications import NotificationsDialog

        self._cancel_auto_hide()
        self._dialog_enter()
        try:
            NotificationsDialog(self.hub, self).exec()
        finally:
            self._dialog_leave()
            self._inside_press = False
            self._last_touch = time.monotonic()

    def open_approvals(self, activate: bool = True) -> None:
        from .approvals import ApprovalsDialog

        self._cancel_auto_hide()
        dialog = self._approvals_dialog
        created = dialog is None or not dialog.isVisible()
        if created:
            dialog = ApprovalsDialog(self.hub, self)
            self._approvals_dialog = dialog
            dialog.destroyed.connect(
                lambda *_args, closed=dialog: self._forget_approvals(closed))
            dialog.finished.connect(
                lambda *_args, closed=dialog: self._forget_approvals(closed))
            if self._focus_mode:
                dialog.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            dialog.show()
            self._dialog_enter()
            if activate and not self._focus_mode:
                dialog.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
                dialog.raise_()
                dialog.activateWindow()
        self._last_touch = time.monotonic()

    def _forget_approvals(self, dialog) -> None:
        if self._approvals_dialog is dialog:
            self._approvals_dialog = None
            self._dialog_leave()
            self._inside_press = False
            self._last_touch = time.monotonic()

    def _on_approval_requested(self) -> None:
        if self.cfg.get("show_approvals", True):
            self.open_approvals(activate=not self._focus_mode)

    def add_files_dialog(self) -> None:
        self._dialog_enter()
        try:
            paths, _filter = QFileDialog.getOpenFileNames(
                None, t("Aggiungi file"), os.path.expanduser("~"), t("Tutti i file (*)")
            )
        finally:
            self._dialog_leave()
            self._inside_press = False
        if not paths:
            return
        self.hub.shelf.add_dropped(paths)
        self._last_touch = time.monotonic()
        self._peek_until = 0.0
        self.reveal()
        self._expanded = True
        self._pinned = True
        self.update()

    def _open_convert_wheel(self, path: str) -> None:
        if self.hub.conversions.get(path):
            return
        groups = self.hub.conversion_groups(path)
        if not groups:
            return
        self._cancel_auto_hide()
        if self._convert_wheel is not None:
            self._convert_wheel.close()
            self._convert_wheel = None
        wheel = ConvertWheel(path, groups, self)
        wheel.selected.connect(
            lambda ext, src=path: self.hub.convert_file(src, ext)
        )
        wheel.closed.connect(self._on_wheel_closed)
        self._convert_wheel = wheel
        wheel.show_at(QCursor.pos())

    def _on_wheel_closed(self) -> None:
        self._convert_wheel = None
        self._last_touch = time.monotonic()
        self.update()

    @staticmethod
    def _open_path(path: str, select: bool) -> None:
        if not path:
            return
        if select and os.path.isfile(path):
            if platform.IS_WINDOWS:
                try:
                    subprocess.Popen(["explorer", "/select," + os.path.normpath(path)])
                    return
                except Exception:
                    pass
            path = os.path.dirname(path) or path
        platform.open_path(path)

    # ------------------------------------------------------------- drops
    @staticmethod
    def _drop_paths(event) -> list[str]:
        try:
            mime = event.mimeData()
            if not mime.hasUrls():
                return []
            out: list[str] = []
            for url in mime.urls():
                if url.isLocalFile():
                    path = url.toLocalFile()
                    if path:
                        out.append(path)
            return out
        except Exception:
            return []

    def dragEnterEvent(self, event) -> None:
        if self._drag_out or self._focus_mode:
            event.ignore()
            return
        if self._drop_paths(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self._dropping = True
            self._last_touch = time.monotonic()
            self.update()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._drag_out or self._focus_mode:
            event.ignore()
            return
        if self._drop_paths(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._dropping = False
        self.update()

    def dropEvent(self, event) -> None:
        if self._drag_out or self._focus_mode:
            event.ignore()
            return
        paths = self._drop_paths(event)
        self._dropping = False
        if not paths:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.hub.shelf.add_dropped(paths)
        self._last_touch = time.monotonic()
        self._peek_until = 0.0
        self._expanded = True
        self._pinned = False
        self.update()

    # ------------------------------------------------------------ auto hide
    def set_focus_mode(self, value: bool) -> None:
        value = bool(value)
        if value == self._focus_mode:
            return
        if self._convert_wheel is not None:
            wheel = self._convert_wheel
            self._convert_wheel = None
            wheel.close()
        self._focus_mode = value
        self._last_touch = time.monotonic()
        self._hover = False
        self._hover_timer.stop()
        self._leave_timer.stop()
        self._expanded = False
        self._icons_only = False
        self._pinned = False
        self._notification = None
        self._peek_until = 0.0
        self._inside_press = False
        self._file_drag = None
        self._dropping = False
        self._fade.stop()
        self._fade_target = ""
        self._auto_hiding = False
        self._hidden_auto = False
        self._user_hidden = False
        self.setWindowOpacity(1.0)
        if value:
            self.hide()
        else:
            self.reveal()
        self.update()
        self.focus_changed.emit(value)

    def reveal(self) -> None:
        if self._focus_mode:
            return
        self._user_hidden = False
        self._hidden_auto = False
        self._auto_hiding = False
        self._peek_until = 0.0
        self._last_touch = time.monotonic()
        self._fade.stop()
        self.show()
        self.raise_()
        self.setWindowOpacity(1.0)

    def hide_by_user(self) -> None:
        self._user_hidden = True
        self._hidden_auto = False
        self._auto_hiding = False
        self._fade.stop()
        self.setWindowOpacity(1.0)
        self.hide()

    def _cancel_auto_hide(self) -> None:
        if self._auto_hiding:
            self._fade.stop()
            self._fade_target = ""
            self._auto_hiding = False
            self._hidden_auto = False
            self.setWindowOpacity(1.0)
        self._last_touch = time.monotonic()

    def _fade_out(self) -> None:
        _LOG.debug("fade_out visible=%s auto_hiding=%s", self.isVisible(), self._auto_hiding)
        if self._auto_hiding or not self.isVisible():
            return
        self._auto_hiding = True
        self._fade.stop()
        self._fade.setStartValue(max(0.0, float(self.windowOpacity())))
        self._fade.setEndValue(0.0)
        self._fade_target = "hide"
        self._fade.start()

    def _fade_in(self) -> None:
        self._fade.stop()
        self.setWindowOpacity(0.0)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade_target = "show"
        self._fade.start()

    def _on_fade_finished(self) -> None:
        target = self._fade_target
        _LOG.debug("fade finished target=%s", target)
        self._fade_target = ""
        if target == "hide":
            self.hide()
            self.setWindowOpacity(1.0)
            self._hidden_auto = True
            self._auto_hiding = False
            self._expanded = False
            self._pinned = False
            self._peek_until = 0.0
        elif target == "show":
            self.setWindowOpacity(1.0)

    def _in_hotzone(self) -> bool:
        try:
            scr = self.screen() or QGuiApplication.primaryScreen()
            if scr is None:
                return False
            geo = scr.availableGeometry()
            pos = QCursor.pos()
            if pos.y() > geo.top() + int(self.cfg.get("hotzone_px", 8)):
                return False
            center = self.x() + self.width() // 2
            return abs(pos.x() - center) <= int(self.cfg.get("hotzone_half_width", 280))
        except Exception:
            return False

    def _peek_show(self) -> None:
        _LOG.debug("peek_show user_hidden=%s hidden_auto=%s visible=%s",
                  self._user_hidden, self._hidden_auto, self.isVisible())
        if self._user_hidden or self._focus_mode:
            return
        self._hidden_auto = False
        self._auto_hiding = False
        self._last_touch = time.monotonic()
        self._peek_until = time.monotonic() + max(0.6, float(self.cfg.get("peek_ms", 2000)) / 1000.0)
        self.show()
        self.raise_()
        self._fade_in()
        _LOG.debug("peek_show done visible=%s", self.isVisible())

    @staticmethod
    def _mouse_buttons_down() -> bool:
        return platform.mouse_buttons_down()

    def _watch_outside_click(self) -> None:
        down = self._mouse_buttons_down()
        was = self._mouse_down
        self._mouse_down = down
        if not down or was:
            return
        if (not self.isVisible() or self._user_hidden or self._inside_press
                or self._dialog_open or self._dropping or self._drag_out
                or self._focus_mode or self._convert_wheel is not None):
            return
        pos = QCursor.pos()
        try:
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, QMenu) and widget.isVisible():
                    if widget.rect().contains(widget.mapFromGlobal(pos)):
                        return
        except Exception:
            pass
        if not self._hit(QPointF(self.mapFromGlobal(pos))):
            self._dismiss_outside()

    def _dismiss_outside(self) -> None:
        if self._recordwall_view:
            self._recordwall_close_outside = True
            self.close_recordwall()
            return
        self._hover = False
        self._hover_timer.stop()
        self._leave_timer.stop()
        self._expanded = False
        self._icons_only = False
        self._pinned = False
        self._peek_until = 0.0
        self._last_touch = time.monotonic()
        self._fade_out()

    def _watch_cursor(self) -> None:
        now = time.monotonic()
        if self._focus_mode or self._convert_wheel is not None:
            return
        if not self.isVisible():
            if self._hidden_auto and not self._user_hidden and self._in_hotzone():
                self._peek_show()
            return
        if (self._peek_until and now > self._peek_until and not self._hover
                and not self._expanded and not self._pinned and not self._dropping
                and not self._drag_out and self._notification is None):
            self._peek_until = 0.0
            self._fade_out()

    # --------------------------------------------------------------- native
    def nativeEvent(self, eventType, message):
        if not platform.IS_WINDOWS:
            return super().nativeEvent(eventType, message)
        if self._recordwall_view:
            return super().nativeEvent(eventType, message)
        from ctypes import wintypes
        try:
            if bytes(eventType) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_NCHITTEST:
                    x = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    local = self.mapFromGlobal(QPoint(x, y))
                    if not self._hit(QPointF(local)):
                        return True, HTTRANSPARENT
        except Exception:
            pass
        return super().nativeEvent(eventType, message)

    def _update_input_mask(self, pill: QRectF, circle: QRectF) -> None:
        if not self._mask_supported():
            return
        if self._recordwall_view:
            region = QRegion(self.rect())
        else:
            region = QRegion(pill.adjusted(-15.0, -15.0, 15.0, 15.0).toRect())
            if circle.width() > 1.0:
                region = region.united(
                    QRegion(circle.adjusted(-14.0, -14.0, 14.0, 14.0).toRect())
                )
        if region != self._mask_region:
            self._mask_region = region
            self.setMask(region)

    @staticmethod
    def _mask_supported() -> bool:
        if not platform.IS_LINUX:
            return False
        try:
            return not QGuiApplication.platformName().lower().startswith("wayland")
        except Exception:
            return False

    def _hit(self, pos: QPointF) -> bool:
        if (self._recordwall_view and self._recordwall_controller is not None
                and QRectF(self._recordwall_controller.geometry()).contains(pos)):
            return True
        pill, circle = self._pill_rect, self._circle_rect
        if pill.isNull():
            pill, circle = self._rects()
        r = self._radius()
        path = QPainterPath()
        path.addRoundedRect(pill, r, r)
        if path.contains(pos):
            return True
        if circle.width() > 1.0:
            cpath = QPainterPath()
            cpath.addEllipse(circle)
            if cpath.contains(pos):
                return True
        return False




