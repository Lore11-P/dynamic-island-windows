from __future__ import annotations

import os
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from .. import config, platform, theme
from ..convert import ConversionManager
from ..i18n import t
from ..shelf import FileShelf
from .activities import ActivitiesProvider
from .approvals import MAX_PENDING as MAX_APPROVALS
from .approvals import ApprovalProvider
from .bluetooth import BluetoothProvider
from .calendar import CalendarProvider
from .clipboard import ClipboardProvider
from .downloads import DownloadsProvider
from .external_agents import ExternalAgentsProvider
from .lyrics import LyricsProvider
from .media import MediaProvider
from .notifications import NotificationsProvider
from .opencode_usage import OpenCodeUsageProvider
from .power import PowerProvider
from .processes import ProcessesProvider
from .quotas import MAX_ROWS as MAX_QUOTA_ROWS
from .quotas import QuotasProvider
from .steam import SteamProvider
from .system import SystemProvider
from .timers import TimersProvider
from .volume import VolumeProvider
from .weather import WeatherProvider
from .workmap import WorkMapProvider


def _epoch(value) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _id_newer(current, previous) -> bool:
    if previous is None:
        return False
    try:
        return int(current) > int(previous)
    except (TypeError, ValueError):
        return str(current) > str(previous)


class Hub(QObject):
    changed = Signal()
    notify = Signal(object)
    approval_requested = Signal()

    def __init__(self, cfg: dict, demo: bool = False, bridge=None):
        super().__init__()
        self.cfg = cfg
        self.demo = demo
        self.bridge = bridge
        self.media: dict | None = None
        self.downloads: list[dict] = []
        self.agents: list[dict] = []
        self.opencode_usage: dict | None = None
        self.workmap: dict | None = None
        self.workmap_sessions: list[dict] = []
        self.workmap_session = str(cfg.get("workmap_session") or "")
        self.system: dict | None = None
        self.processes: list[dict] = []
        self.processes_count = 0
        self.net_rate = 0.0
        self.weather: dict | None = None
        self.shelf = FileShelf(int(cfg.get("max_files", 20)))
        self.files = self.shelf.items()
        self.shelf.changed.connect(self._on_shelf)
        self.bluetooth: list[dict] = []
        self.bluetooth_radio = "Unknown"
        self.clipboard: list[dict] = []
        self.timers: list[dict] = []
        self.lyrics: dict | None = None
        self.battery: dict | None = None
        self.volume: dict | None = None
        self.notifications: list[dict] = []
        self.notifications_latest = None
        self.notifications_hidden: set = set()
        self.quotas: list[dict] = []
        self.calendar: list[dict] = []
        self.calendar_error: str | None = None
        self.approvals: list[dict] = []
        self.approvals_error: str | None = None
        self._approvals_primed = False
        self._approvals_count = 0
        self._approvals_ids: set = set()
        self._lyrics_track: tuple | None = None
        self._lyrics_seq = 0
        self._volume_sig: tuple | None = None
        self._volume_hud_at = 0.0
        self._volume_pending: tuple[int, bool] | None = None
        self._volume_hud_timer = QTimer(self)
        self._volume_hud_timer.setSingleShot(True)
        self._volume_hud_timer.timeout.connect(self._flush_volume_hud)
        self._notifications_primed = False
        self._notifications_started = time.time()
        self._notifications_seen: deque = deque(maxlen=500)
        self._bt_connected: set[str] = set()
        self._bt_primed = False
        self.converter = ConversionManager()
        self.conversions: dict[str, str] = {}
        self.converter.started.connect(self._on_convert_started)
        self.converter.finished.connect(self._on_convert_finished)
        self.converter.failed.connect(self._on_convert_failed)
        self._media_state: dict = {"active": None, "at": 0.0}
        self._dl_items: list[dict] = []
        self._steam_items: list[dict] = []
        self._agent_items: list[dict] = []
        self._external_items: list[dict] = []
        self._providers: list = []
        self._log = lambda *a: None

        self.media_provider: MediaProvider | None = None
        self.downloads_provider: DownloadsProvider | None = None
        self.steam_provider: SteamProvider | None = None
        self.agents_provider: ActivitiesProvider | None = None
        self.external_provider: ExternalAgentsProvider | None = None
        self.bluetooth_provider: BluetoothProvider | None = None
        self.opencode_provider: OpenCodeUsageProvider | None = None
        self.system_provider: SystemProvider | None = None
        self.processes_provider: ProcessesProvider | None = None
        self.weather_provider: WeatherProvider | None = None
        self.workmap_provider: WorkMapProvider | None = None
        self.clipboard_provider: ClipboardProvider | None = None
        self.timers_provider: TimersProvider | None = None
        self.lyrics_provider: LyricsProvider | None = None
        self.power_provider: PowerProvider | None = None
        self.volume_provider: VolumeProvider | None = None
        self.notifications_provider: NotificationsProvider | None = None
        self.quotas_provider: QuotasProvider | None = None
        self.calendar_provider: CalendarProvider | None = None
        self.approvals_provider: ApprovalProvider | None = None

        if demo:
            self._load_demo()
            return

        self.media_provider = MediaProvider(cfg)
        self.media_provider.updated.connect(self._on_media)
        self._providers.append(self.media_provider)

        if cfg.get("show_downloads", True):
            self.downloads_provider = DownloadsProvider(cfg)
            self.downloads_provider.updated.connect(self._on_downloads)
            self.downloads_provider.completed.connect(self._on_completed)
            if bridge is not None:
                self.downloads_provider.set_bridge(bridge)
            self._providers.append(self.downloads_provider)

        if cfg.get("show_steam", True):
            self.steam_provider = SteamProvider(cfg)
            self.steam_provider.updated.connect(self._on_steam)
            self.steam_provider.completed.connect(self._on_completed)
            self._providers.append(self.steam_provider)

        if cfg.get("show_agents", True):
            self.agents_provider = ActivitiesProvider(cfg)
            self.agents_provider.updated.connect(self._on_agents)
            self._providers.append(self.agents_provider)

        if cfg.get("show_external_agents", True):
            self.external_provider = ExternalAgentsProvider(cfg)
            self.external_provider.updated.connect(self._on_external)
            self._providers.append(self.external_provider)

        if cfg.get("show_workmap", True):
            self.workmap_provider = WorkMapProvider(cfg, self.workmap_session)
            self.workmap_provider.updated.connect(self._on_workmap)
            self._providers.append(self.workmap_provider)

        if cfg.get("show_bluetooth", True):
            self.bluetooth_provider = BluetoothProvider(cfg)
            self.bluetooth_provider.updated.connect(self._on_bluetooth)
            self._providers.append(self.bluetooth_provider)

        if cfg.get("show_opencode", True):
            self.opencode_provider = OpenCodeUsageProvider(cfg)
            self.opencode_provider.updated.connect(self._on_opencode)
            self._providers.append(self.opencode_provider)

        if cfg.get("show_system", True):
            self.system_provider = SystemProvider(cfg)
            self.system_provider.updated.connect(self._on_system)
            self._providers.append(self.system_provider)

        if cfg.get("show_processes", True):
            self.processes_provider = ProcessesProvider(cfg)
            self.processes_provider.updated.connect(self._on_processes)
            self._providers.append(self.processes_provider)

        if cfg.get("show_weather", True):
            self.weather_provider = WeatherProvider(cfg)
            self.weather_provider.updated.connect(self._on_weather)
            self._providers.append(self.weather_provider)

        if cfg.get("show_clipboard", False):
            self.clipboard_provider = ClipboardProvider(cfg)
            self.clipboard_provider.updated.connect(self._on_clipboard)
            self.clipboard = self.clipboard_provider.items()
            self._providers.append(self.clipboard_provider)

        if cfg.get("show_timers", True):
            self.timers_provider = TimersProvider(cfg)
            self.timers_provider.updated.connect(self._on_timers)
            self.timers_provider.finished.connect(self._on_timer_finished)
            self.timers = self.timers_provider.entries()
            self._providers.append(self.timers_provider)

        if cfg.get("show_lyrics", True):
            self.lyrics_provider = LyricsProvider(cfg)
            self.lyrics_provider.updated.connect(self._on_lyrics)
            self._providers.append(self.lyrics_provider)

        if cfg.get("show_battery", True):
            self.power_provider = PowerProvider(cfg)
            self.power_provider.updated.connect(self._on_power)
            self._providers.append(self.power_provider)

        if cfg.get("show_volume_hud", True):
            self.volume_provider = VolumeProvider(cfg)
            self.volume_provider.updated.connect(self._on_volume)
            self._providers.append(self.volume_provider)

        if cfg.get("show_notifications", True):
            self.notifications_provider = NotificationsProvider(cfg)
            self.notifications_provider.updated.connect(self._on_notifications)
            self._providers.append(self.notifications_provider)

        if cfg.get("show_quotas", True):
            self.quotas_provider = QuotasProvider(cfg)
            self.quotas_provider.updated.connect(self._on_quotas)
            self._providers.append(self.quotas_provider)

        if cfg.get("show_calendar_events", True):
            self.calendar_provider = CalendarProvider(cfg)
            self.calendar_provider.updated.connect(self._on_calendar)
            self._providers.append(self.calendar_provider)

        if cfg.get("show_approvals", True):
            self.approvals_provider = ApprovalProvider(cfg)
            self.approvals_provider.updated.connect(self._on_approvals)
            self._providers.append(self.approvals_provider)

    def set_logger(self, fn) -> None:
        self._log = fn
        for p in self._providers:
            try:
                p.set_logger(fn)
            except Exception:
                pass

    def start(self) -> None:
        for p in self._providers:
            try:
                started = p.start()
            except Exception as exc:
                self._log(f"provider start failed: {exc}")
                if p is self.approvals_provider:
                    self.approvals_error = str(exc) or t("Approvazioni non disponibili")
                continue
            if p is self.approvals_provider:
                if started is False:
                    message = getattr(p, "error", "") or t("Approvazioni non disponibili")
                    self.approvals_error = message
                    self._log(
                        f"approvals: server unavailable ({message}); approvals disabled")
                else:
                    self.approvals_error = None

    def stop(self) -> None:
        for p in self._providers:
            try:
                p.stop()
            except Exception:
                pass

    # ------------------------------------------------------------------ data
    def _on_media(self, state: dict) -> None:
        self._media_state = state
        self._rebuild()

    def _on_downloads(self, payload: dict) -> None:
        self._dl_items = payload.get("items") or []
        self._rebuild()

    def _on_steam(self, payload: dict) -> None:
        self._steam_items = payload.get("items") or []
        self._rebuild()

    def _on_agents(self, payload: dict) -> None:
        self._agent_items = payload.get("sessions") or []
        self._rebuild()

    def _on_external(self, payload: dict) -> None:
        self._external_items = payload.get("sessions") or []
        self._rebuild()

    def _on_bluetooth(self, payload: dict) -> None:
        devices: list[dict] = []
        for d in payload.get("devices") or []:
            if not isinstance(d, dict):
                continue
            name = (d.get("name") or "").strip()
            if not name:
                continue
            connected = bool(d.get("connected"))
            devices.append({
                "id": d.get("id") or name,
                "name": name,
                "address": d.get("address") or "",
                "connected": connected,
                "paired": bool(d.get("paired", True)),
                "status": d.get("status") or ("Connected" if connected else "Disconnected"),
                "category": d.get("category") or "Bluetooth",
            })
        devices.sort(key=lambda x: (not x["connected"], x["name"].lower()))
        self.bluetooth = devices
        self.bluetooth_radio = payload.get("radio") or "Unknown"

        if self.bluetooth_radio == "Unknown" and not devices:
            self.changed.emit()
            return

        connected_ids = {d["id"] for d in devices if d["connected"]}
        if not self._bt_primed:
            self._bt_connected = connected_ids
            self._bt_primed = True
        else:
            new = [d for d in devices if d["connected"] and d["id"] not in self._bt_connected]
            lost = [d for d in devices if not d["connected"] and d["id"] in self._bt_connected]
            if new:
                if len(new) == 1:
                    title, subtitle = t("Dispositivo connesso"), new[0]["name"]
                else:
                    title, subtitle = f"{len(new)} " + t("dispositivi connessi"), "Bluetooth"
                self.notify.emit({"kind": "bluetooth", "title": title,
                                  "subtitle": subtitle, "accent": theme.GREEN})
            elif lost:
                if len(lost) == 1:
                    title, subtitle = t("Dispositivo disconnesso"), lost[0]["name"]
                else:
                    title, subtitle = f"{len(lost)} " + t("dispositivi disconnessi"), "Bluetooth"
                self.notify.emit({"kind": "bluetooth", "title": title,
                                  "subtitle": subtitle, "accent": theme.ACCENT})
            self._bt_connected = connected_ids
        self.changed.emit()

    def _on_opencode(self, payload) -> None:
        data = payload if isinstance(payload, dict) else None
        if data == self.opencode_usage:
            return
        self.opencode_usage = data
        self.changed.emit()

    def _on_workmap(self, payload) -> None:
        data = payload if isinstance(payload, dict) else {}
        board = data.get("map")
        self.workmap = board if isinstance(board, dict) else None
        self.workmap_sessions = data.get("sessions") or []
        self.workmap_session = data.get("selected") or ""
        self.changed.emit()

    def select_workmap_session(self, sid: str) -> None:
        self.workmap_session = sid or ""
        self.cfg["workmap_session"] = self.workmap_session
        config.save_config(self.cfg)
        if self.workmap_provider is not None:
            self.workmap_provider.select(self.workmap_session)
        self.changed.emit()

    def _on_system(self, payload) -> None:
        data = payload if isinstance(payload, dict) else None
        if data == self.system:
            return
        self.system = data
        self.changed.emit()

    def _on_processes(self, payload) -> None:
        data = payload if isinstance(payload, dict) else {}
        self.processes = [p for p in data.get("items") or [] if isinstance(p, dict)]
        self.processes_count = int(data.get("count") or 0)
        self.net_rate = float(data.get("net_rate") or 0.0)
        self.changed.emit()

    def _on_weather(self, payload) -> None:
        data = payload if isinstance(payload, dict) else None
        if data == self.weather:
            return
        self.weather = data
        self.changed.emit()

    def _on_clipboard(self, payload) -> None:
        self.clipboard = [e for e in payload or [] if isinstance(e, dict)]
        self.changed.emit()

    def _on_shelf(self) -> None:
        self.files = self.shelf.items()
        self.changed.emit()

    def _on_convert_started(self, job: str, src: str, target: str) -> None:
        self.conversions[src] = target
        self.changed.emit()

    def _on_convert_finished(self, job: str, src: str, out: str) -> None:
        self.conversions.pop(src, None)
        self.shelf.add([out])
        ext = os.path.splitext(out)[1].lstrip(".").upper()
        self.notify.emit({
            "kind": "complete",
            "title": t("Conversione completata"),
            "subtitle": f"{os.path.basename(src)} \u2192 {ext}",
            "accent": theme.GREEN,
        })
        self.changed.emit()

    def _on_convert_failed(self, job: str, src: str, target: str, error: str) -> None:
        self.conversions.pop(src, None)
        self._log(f"conversion failed: {src} -> {target}: {error}")
        clean = " ".join(str(error).split())
        self.notify.emit({
            "kind": "error",
            "title": t("Conversione non riuscita"),
            "subtitle": f"{os.path.basename(src)}: {clean}"[:160],
            "accent": theme.RED,
        })
        self.changed.emit()

    def conversion_groups(self, path) -> list[tuple[str, list[dict]]]:
        return self.converter.groups_for(path)

    def can_convert(self, path) -> bool:
        return self.converter.can_convert(path)

    def convert_file(self, path, target: str) -> bool:
        return self.converter.start(path, target)

    def add_files(self, paths) -> None:
        self.shelf.add_dropped(paths)

    def clear_files(self) -> None:
        self.shelf.clear()

    def copy_clipboard(self, entry_id: str) -> bool:
        if self.clipboard_provider is None:
            return False
        return self.clipboard_provider.copy(entry_id)

    def toggle_clipboard_pin(self, entry_id: str) -> None:
        if self.clipboard_provider is not None:
            self.clipboard_provider.toggle_pin(entry_id)

    def remove_clipboard(self, entry_id: str) -> None:
        if self.clipboard_provider is not None:
            self.clipboard_provider.remove(entry_id)

    def clear_clipboard(self, keep_pinned: bool = False) -> None:
        if self.clipboard_provider is not None:
            self.clipboard_provider.clear(keep_pinned)

    def _on_timers(self, payload) -> None:
        self.timers = [e for e in payload or [] if isinstance(e, dict)]
        self.changed.emit()

    def _on_lyrics(self, payload) -> None:
        if not isinstance(payload, dict):
            return
        track = self._lyrics_track or ("", "", 0)
        try:
            duration = int(round(float(payload.get("duration") or 0)))
        except (TypeError, ValueError):
            duration = 0
        try:
            track_duration = int(round(float(track[2] or 0)))
        except (TypeError, ValueError):
            track_duration = 0
        title = str(payload.get("title") or "").strip()
        artist = str(payload.get("artist") or "").strip()
        if (title, artist, duration) != (track[0], track[1], track_duration):
            return
        try:
            seq = int(payload.get("seq"))
        except (TypeError, ValueError):
            seq = None
        if seq is not None:
            if seq < self._lyrics_seq:
                return
            self._lyrics_seq = seq
        self.lyrics = payload
        self.changed.emit()

    def _on_power(self, payload) -> None:
        self.battery = payload if isinstance(payload, dict) else None
        self.changed.emit()

    def _on_volume(self, payload) -> None:
        data = payload if isinstance(payload, dict) else None
        self.volume = data
        if data is None:
            self._volume_pending = None
            self._volume_hud_timer.stop()
            self.changed.emit()
            return
        try:
            level = max(0, min(100, int(round(float(data.get("level") or 0)))))
        except (TypeError, ValueError):
            level = 0
        muted = bool(data.get("muted"))
        signature = (level, muted)
        if self._volume_sig is None:
            self._volume_sig = signature
            self.changed.emit()
            return
        if signature == self._volume_sig:
            self.changed.emit()
            return
        previous_muted = self._volume_sig[1]
        self._volume_sig = signature
        if muted != previous_muted:
            self._volume_pending = None
            self._volume_hud_timer.stop()
            self._emit_volume_hud(level, muted)
        else:
            now = time.monotonic()
            if now - self._volume_hud_at >= 0.5:
                self._volume_pending = None
                self._volume_hud_timer.stop()
                self._emit_volume_hud(level, muted)
            else:
                self._volume_pending = (level, muted)
                if not self._volume_hud_timer.isActive():
                    delay = max(50, int((0.5 - (now - self._volume_hud_at)) * 1000))
                    self._volume_hud_timer.start(delay)
        self.changed.emit()

    def _emit_volume_hud(self, level: int, muted: bool) -> None:
        if not self.cfg.get("show_volume_hud", True):
            return
        self._volume_hud_at = time.monotonic()
        subtitle = f"{level}% \u00b7 {t('muto')}" if muted else f"{level}%"
        self.notify.emit({
            "kind": "volume",
            "title": t("Volume"),
            "subtitle": subtitle,
            "progress": level / 100.0,
            "accent": theme.ACCENT,
            "muted": muted,
        })

    def _flush_volume_hud(self) -> None:
        pending = self._volume_pending
        self._volume_pending = None
        if pending is None:
            return
        self._emit_volume_hud(*pending)

    def _on_notifications(self, payload) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            return
        try:
            limit = max(1, int(self.cfg.get("notification_rows", 30)))
        except (TypeError, ValueError):
            limit = 30
        items = [i for i in payload.get("items") or [] if isinstance(i, dict)][:limit]
        latest = payload.get("latest_id")
        if latest is None and items:
            latest = items[0].get("id")
        previous_latest = self.notifications_latest
        self.notifications = items
        if not self._notifications_primed:
            if items:
                self._notifications_primed = True
                for item in items:
                    self._remember_notification(item.get("id"))
                self.notifications_latest = latest
            self.changed.emit()
            return

        seen_before = set(self._notifications_seen)
        for item in items:
            self._remember_notification(item.get("id"))
        unseen = [item for item in items if item.get("id") not in seen_before]
        self.notifications_latest = latest
        if unseen and self.cfg.get("show_notifications", True):
            newest = max(unseen, key=lambda item: _epoch(item.get("at")))
            if (_epoch(newest.get("at")) > self._notifications_started
                    or _id_newer(newest.get("id"), previous_latest)):
                title = " ".join(str(newest.get("title") or "").split())
                body = " ".join(str(newest.get("body") or "").split())
                text = " \u00b7 ".join(part for part in (title, body) if part)
                app = str(newest.get("app") or "").strip() or "App"
                self.notify.emit({
                    "kind": "notification",
                    "title": app,
                    "subtitle": text[:120],
                    "accent": theme.ACCENT_NOTIFY,
                })
        self.changed.emit()

    def _remember_notification(self, notification_id) -> None:
        if notification_id is not None and notification_id not in self._notifications_seen:
            self._notifications_seen.append(notification_id)

    def _on_quotas(self, payload) -> None:
        data = payload if isinstance(payload, dict) else {}
        items = [dict(item) for item in data.get("items") or []
                 if isinstance(item, dict)][:MAX_QUOTA_ROWS]
        self.quotas = items
        self.changed.emit()

    def _on_calendar(self, payload) -> None:
        data = payload if isinstance(payload, dict) else {}
        try:
            limit = max(0, int(self.cfg.get("max_calendar_rows", 3)))
        except (TypeError, ValueError):
            limit = 3
        self.calendar = [dict(item) for item in data.get("items") or []
                         if isinstance(item, dict)][:limit]
        error = data.get("error")
        self.calendar_error = error if isinstance(error, str) and error else None
        self.changed.emit()

    def _on_approvals(self, payload) -> None:
        items = [dict(item) for item in payload or []
                 if isinstance(item, dict)][:MAX_APPROVALS]
        self.approvals = items
        current_ids = {item.get("id") for item in items if item.get("id") is not None}
        unseen = [item for item in items if item.get("id") not in self._approvals_ids]
        self._approvals_ids = current_ids
        self._approvals_primed = True
        self._approvals_count = len(items)
        if unseen:
            self._approval_alert(unseen[-1])
        self.changed.emit()

    def _approval_alert(self, item: dict) -> None:
        tool = " ".join(str(item.get("tool") or "").split()) or t("Agente")
        summary = " ".join(str(item.get("summary") or "").split())
        subtitle = f"{tool} \u00b7 {summary}" if summary else tool
        self.notify.emit({
            "kind": "approval",
            "title": t("Approvazione richiesta"),
            "subtitle": subtitle[:120],
            "accent": theme.ACCENT,
        })
        self.approval_requested.emit()

    def resolve_approval(self, request_id: str, allow: bool) -> bool:
        provider = self.approvals_provider
        if provider is None:
            if not self.demo:
                return False
            kept = [item for item in self.approvals if item.get("id") != request_id]
            if len(kept) == len(self.approvals):
                return False
            self.approvals = kept
            self._approvals_count = len(kept)
            self._approvals_ids = {item.get("id") for item in kept}
            self.changed.emit()
            return True
        try:
            return bool(provider.resolve(request_id, allow))
        except Exception:
            return False

    def deny_all_approvals(self) -> int:
        provider = self.approvals_provider
        if provider is None:
            if not self.demo:
                return 0
            count = len(self.approvals)
            if count:
                self.approvals = []
                self._approvals_count = 0
                self._approvals_ids = set()
                self.changed.emit()
            return count
        try:
            return int(provider.deny_all())
        except Exception:
            return 0

    def calendar_join(self, item: dict) -> bool:
        url = str((item or {}).get("join_url") or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            return False
        platform.open_url(url)
        return True

    def quotas_count(self) -> int:
        return len(self.quotas)

    def approvals_count(self) -> int:
        return len(self.approvals)

    def install_claude_hook(self) -> tuple[bool, str]:
        """Run the bundled installer; never raises and never shells out."""
        try:
            import contextlib
            import importlib.util
            import io

            path = config.SCRIPTS_DIR / "install_claude_hook.py"
            spec = importlib.util.spec_from_file_location(
                "dynamic_island_install_claude_hook", path)
            if spec is None or spec.loader is None:
                return False, t("Script di configurazione non trovato.")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            with contextlib.redirect_stdout(io.StringIO()):
                module.install()
            return True, t("Hook installato in {path}").format(
                path=module.settings_path())
        except Exception as exc:
            message = str(exc).strip() or type(exc).__name__
            return False, t(message)

    def notifications_count(self) -> int:
        return len(self.notifications)

    def open_notification(self, item) -> bool:
        if self.notifications_provider is None:
            return False
        return bool(self.notifications_provider.open_app(item))

    def lyrics_line(self) -> str:
        payload = self.lyrics
        if not isinstance(payload, dict):
            return ""
        lines = payload.get("lines") or []
        position = self.position_now()
        current = ""
        best = None
        for entry in lines:
            try:
                at, text = entry
                at = float(at)
            except (TypeError, ValueError):
                continue
            if at <= position and (best is None or at >= best):
                best = at
                current = str(text)
        return current

    def _on_timer_finished(self, info: dict) -> None:
        info = info if isinstance(info, dict) else {}
        kind = info.get("kind") or ""
        phase = info.get("phase") or ""
        label = str(info.get("label") or "")
        if kind == "pomodoro" and phase == "break":
            title, accent = t("Pausa terminata"), theme.ACCENT
        elif kind == "pomodoro":
            title, accent = t("Pomodoro completato"), theme.GREEN
        else:
            title, accent = t("Timer completato"), theme.GREEN
        self.notify.emit({
            "kind": "complete",
            "title": title,
            "subtitle": label or t("Timer"),
            "accent": accent,
        })
        try:
            QApplication.beep()
        except Exception:
            pass

    def start_countdown(self, seconds, label: str = ""):
        if self.timers_provider is None:
            return None
        return self.timers_provider.start_countdown(seconds, label)

    def start_pomodoro(self, work_min=25, break_min=5, label: str = "Pomodoro"):
        if self.timers_provider is None:
            return None
        return self.timers_provider.start_pomodoro(work_min, break_min, label)

    def toggle_pause(self, entry_id: str) -> bool:
        if self.timers_provider is None:
            return False
        return self.timers_provider.toggle_pause(entry_id)

    def cancel_timer(self, entry_id: str) -> bool:
        if self.timers_provider is None:
            return False
        return self.timers_provider.cancel(entry_id)

    def _on_completed(self, info: dict) -> None:
        kind = info.get("kind", "download")
        title = t("Download Steam completato") if kind == "steam" else t("Download completato")
        self.notify.emit({
            "kind": "complete",
            "title": title,
            "subtitle": info.get("name") or "",
            "accent": theme.GREEN,
            "path": info.get("path") or "",
        })

    def _rebuild(self) -> None:
        active = (self._media_state or {}).get("active")
        self.media = active if isinstance(active, dict) and active.get("title") else None

        track = None
        if self.media:
            try:
                duration = int(round(float(self.media.get("durationSec") or 0.0)))
            except (TypeError, ValueError):
                duration = 0
            track = (str(self.media.get("title") or "").strip(),
                     str(self.media.get("artist") or "").strip(), duration)
        if track != self._lyrics_track:
            self._lyrics_track = track
            self._lyrics_seq = 0
            self.lyrics = None
            if self.lyrics_provider is not None:
                if track is None:
                    self.lyrics_provider.set_track("", "", 0)
                else:
                    self.lyrics_provider.set_track(track[0], track[1], track[2])

        downloads: list[dict] = []
        if self.cfg.get("show_steam", True):
            for it in self._steam_items:
                total = float(it.get("total") or 0)
                downloaded = float(it.get("downloaded") or 0)
                speed = float(it.get("speed") or 0)
                progress = it.get("progress")
                if it.get("queued"):
                    subtitle = "Steam \u00b7 " + t("in coda")
                elif progress is not None and total > 0:
                    parts = ["Steam", f"{progress * 100:.0f}%"]
                    if speed > 0:
                        parts.append(theme.format_speed(speed))
                    else:
                        parts.append(f"{theme.format_bytes(downloaded)} / {theme.format_bytes(total)}")
                    subtitle = " \u00b7 ".join(parts)
                else:
                    subtitle = f"Steam \u00b7 {theme.format_bytes(downloaded)}"
                downloads.append({
                    "id": it.get("id"),
                    "kind": "steam",
                    "name": it.get("name") or "Steam",
                    "subtitle": subtitle,
                    "progress": progress,
                    "speed": speed,
                    "downloaded": downloaded,
                    "total": total,
                    "path": it.get("path"),
                    "accent": theme.ACCENT_STEAM,
                })

        if self.cfg.get("show_downloads", True):
            for it in self._dl_items:
                speed = float(it.get("speed") or 0)
                size = float(it.get("bytes") or 0)
                total = float(it.get("total") or 0)
                progress = it.get("progress")
                parts = ["Download"]
                if progress is not None:
                    parts.append(f"{float(progress) * 100:.0f}%")
                if total > 0:
                    parts.append(f"{theme.format_bytes(size)} / {theme.format_bytes(total)}")
                else:
                    parts.append(theme.format_bytes(size))
                if it.get("paused"):
                    parts.append(t("in pausa"))
                elif speed > 0:
                    parts.append(theme.format_speed(speed))
                downloads.append({
                    "id": it.get("id"),
                    "kind": "download",
                    "name": it.get("name") or "Download",
                    "subtitle": " \u00b7 ".join(parts),
                    "progress": progress,
                    "speed": speed,
                    "downloaded": size,
                    "total": total,
                    "path": it.get("path"),
                    "accent": theme.ACCENT_DOWNLOAD,
                })

        downloads.sort(key=lambda d: (d["kind"] != "steam", -d.get("speed", 0.0)))
        self.downloads = downloads

        agents: list[dict] = []
        if self.cfg.get("show_agents", True):
            combined = list(self._agent_items) + list(self._external_items)
            combined.sort(key=lambda s: s.get("last_activity") or 0, reverse=True)
            for s in combined:
                if not s.get("is_active"):
                    continue
                directory = s.get("directory") or ""
                agents.append({
                    "id": s.get("id"),
                    "source": s.get("source") or "opencode",
                    "title": s.get("title") or t("Sessione"),
                    "agent": s.get("agent") or "agent",
                    "activity": s.get("activity") or t("working"),
                    "model": s.get("model") or "",
                    "directory": directory,
                    "todo": s.get("current_todo"),
                    "todos_done": s.get("todos_done") or 0,
                    "todos_total": s.get("todos_total") or 0,
                    "elapsed": s.get("tool_elapsed_s"),
                    "is_subagent": bool(s.get("is_subagent")),
                    "accent": theme.ACCENT_AGENT,
                })
        self.agents = agents
        self.changed.emit()

    # ------------------------------------------------------------------ demo
    def _load_demo(self) -> None:
        self.media = {
            "id": "demo",
            "app": "Spotify",
            "title": "Midnight City",
            "artist": "M83",
            "album": "Hurry Up, We're Dreaming",
            "status": "Playing",
            "positionSec": 83.0,
            "durationSec": 244.0,
            "thumb": None,
        }
        self._media_state = {"active": self.media, "at": 0.0}
        self.downloads = [
            {
                "id": "steam:220200", "kind": "steam", "name": "Kerbal Space Program",
                "subtitle": "Steam \u00b7 42% \u00b7 18.2 MB/s", "progress": 0.42,
                "speed": 19.1e6, "downloaded": 1.9e9, "total": 4.5e9,
                "path": "", "accent": theme.ACCENT_STEAM,
            },
            {
                "id": "dl:blender", "kind": "download", "name": "blender-4.5.1-windows-x64.msi",
                "subtitle": "Download \u00b7 184 MB \u00b7 6.2 MB/s", "progress": None,
                "speed": 6.5e6, "downloaded": 184e6, "total": 0.0,
                "path": "", "accent": theme.ACCENT_DOWNLOAD,
            },
        ]
        self.agents = [
            {
                "id": "ses_demo", "title": "Rifattorizza il pannello impostazioni",
                "agent": "build", "activity": "editing src/ui/island.py",
                "model": "DeepSeek V4.1 Flash", "directory": "DynamicIsland",
                "todo": "Aggiungere la modalit\u00e0 split",
                "todos_done": 3, "todos_total": 7, "elapsed": 74.0,
                "is_subagent": False, "accent": theme.ACCENT_AGENT,
            },
            {
                "id": "ses_demo2", "title": "Analizza i log di Steam",
                "agent": "explore", "activity": "searching web",
                "model": "DeepSeek V4.1 Flash", "directory": "Downloads",
                "todo": None, "todos_done": 0, "todos_total": 0, "elapsed": 12.0,
                "is_subagent": True, "accent": theme.ACCENT_AGENT,
            },
        ]
        self.processes = [
            {"pid": 4120, "name": "chrome.exe", "cpu": 18.0, "ram": 1_480_000_000,
             "gpu": 4.0, "gpu_mem": 220_000_000, "net": 14},
            {"pid": 8860, "name": "opencode.exe", "cpu": 9.0, "ram": 720_000_000,
             "gpu": 0.0, "gpu_mem": 0, "net": 6},
            {"pid": 2212, "name": "DynamicIsland.exe", "cpu": 3.0, "ram": 180_000_000,
             "gpu": 0.0, "gpu_mem": 0, "net": 2},
            {"pid": 7716, "name": "Spotify.exe", "cpu": 2.0, "ram": 310_000_000,
             "gpu": 0.0, "gpu_mem": 0, "net": 9},
            {"pid": 3108, "name": "explorer.exe", "cpu": 1.0, "ram": 240_000_000,
             "gpu": 0.0, "gpu_mem": 0, "net": 1},
            {"pid": 9984, "name": "msedge.exe", "cpu": 1.0, "ram": 520_000_000,
             "gpu": 0.0, "gpu_mem": 0, "net": 5},
            {"pid": 1456, "name": "steam.exe", "cpu": 0.0, "ram": 410_000_000,
             "gpu": 0.0, "gpu_mem": 0, "net": 4},
            {"pid": 6672, "name": "Discord.exe", "cpu": 0.0, "ram": 290_000_000,
             "gpu": 0.0, "gpu_mem": 0, "net": 7},
            {"pid": 5320, "name": "python.exe", "cpu": 0.0, "ram": 120_000_000,
             "gpu": 0.0, "gpu_mem": 0, "net": 0},
            {"pid": 8888, "name": "nvcontainer.exe", "cpu": 0.0, "ram": 90_000_000,
             "gpu": 0.0, "gpu_mem": 0, "net": 0},
        ]
        self.processes_count = 187
        self.net_rate = 1.4e6
        self.weather = {
            "temp": 14.0, "desc": t("Parz. nuvoloso"), "icon": "cloud-sun",
            "city": "Roma", "at": 0.0,
        }
        now = time.time()
        self.battery = {
            "percent": 72, "plugged": False, "charging": False,
            "secsleft": None, "at": now,
        }
        self.volume = {"level": 42, "muted": False, "at": now}
        self.lyrics = {
            "title": "Midnight City", "artist": "M83", "have_lyrics": True,
            "lines": [
                (0.0, "La citt\u00e0 si accende"),
                (42.0, "Mezzanotte sui vetri"),
                (96.0, "Il vento tra i palazzi"),
            ],
        }
        self._lyrics_track = ("Midnight City", "M83", 244)
        self.notifications = [
            {
                "id": 2, "app": "Teams", "title": "Riunione alle 16:00",
                "body": "Sala 3 \u00b7 progetto Dynamic Island",
                "at": now - 60, "aumid": "",
            },
            {
                "id": 1, "app": "Store", "title": "Aggiornamenti disponibili",
                "body": "3 app da aggiornare", "at": now - 900, "aumid": "",
            },
        ]
        self.notifications_latest = 2
        self.quotas = [
            {"provider": "Codex", "label": "5h", "percent": 42.0,
             "detail": t("piano {plan}").format(plan="plus"),
             "reset_at": int(now + 3600), "tone": "ok"},
            {"provider": "Codex", "label": t("Settimana"), "percent": 12.5,
             "detail": t("piano {plan}").format(plan="plus"),
             "reset_at": int(now + 86400), "tone": "ok"},
            {"provider": "Claude", "label": t("contesto"), "percent": 68.0,
             "detail": "68k / 100k token", "reset_at": None, "tone": "ok"},
        ]
        self.calendar = [
            {"id": "demo-ev-1", "title": "Standup design", "start": int(now + 1800),
             "end": int(now + 3600), "all_day": False, "location": "Meet",
             "join_url": "https://meet.example.com/dynamic-island",
             "calendar": "Lavoro"},
            {"id": "demo-ev-2", "title": "Rilascio B4", "start": int(now + 86400),
             "end": int(now + 90000), "all_day": True, "location": "",
             "join_url": "", "calendar": "Lavoro"},
        ]
        self.calendar_error = None
        self.approvals = [{
            "id": "demo-approval", "source": "claude", "tool": "Bash",
            "summary": "npm test", "details": "npm test -- --runInBand",
            "cwd": "DynamicIsland", "created": now - 12.0, "waiting_s": 12.0,
            "timeout_s": 240.0,
        }]
        self._approvals_count = len(self.approvals)
        self._approvals_ids = {item.get("id") for item in self.approvals}
        self._approvals_primed = True

    def demo_tick(self, dt: float) -> None:
        if not self.demo or not self.media:
            return
        self.media["positionSec"] = (float(self.media["positionSec"]) + dt) % float(
            self.media["durationSec"] or 240.0)
        self._media_state = {"active": self.media, "at": 0.0}

    def position_now(self) -> float:
        if self.demo and self.media:
            return float(self.media.get("positionSec") or 0.0)
        if self.media_provider:
            return self.media_provider.position_now()
        return 0.0
