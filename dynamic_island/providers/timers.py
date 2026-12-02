"""Countdowns, Pomodoro phases and stopwatches in the GUI thread.

The clock is injectable (``now`` arguments) so tests can tick deterministically.
State is persisted to ``timers.json``; countdowns keep their remaining time and
timers that expired while the app was closed are dropped on load.
"""
from __future__ import annotations

import json
import math
import os
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from .. import config

KINDS = ("countdown", "pomodoro", "stopwatch")
MAX_ACTIVE = 4
SAVE_EVERY = 5.0


def _number(value, fallback: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(fallback)
    return number if math.isfinite(number) else float(fallback)


class TimersProvider(QObject):
    updated = Signal(object)
    finished = Signal(object)

    def __init__(self, cfg: dict | None = None, data_dir=None):
        super().__init__()
        self._dir = Path(data_dir) if data_dir is not None else config.DATA_DIR
        self._json = self._dir / "timers.json"
        self._items: list[dict] = []
        self._log = lambda *a: None
        self._running = False
        self._last_save = float("-inf")
        self._signature = None
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._tick)
        self._load()

    def set_logger(self, fn) -> None:
        self._log = fn

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._timer.start()
        self._emit(force=True)

    def stop(self) -> None:
        self._running = False
        self._timer.stop()
        self._save()

    def entries(self) -> list[dict]:
        return [{k: v for k, v in e.items() if k != "_last"} for e in self._items]

    def active_count(self) -> int:
        return len(self._items)

    # ------------------------------------------------------------- mutations
    def start_countdown(self, seconds, label: str = "",
                        now: float | None = None) -> str | None:
        total = max(1, int(round(_number(seconds, 0.0))))
        return self._add("countdown", total, label, now)

    def start_pomodoro(self, work_min=25, break_min=5, label: str = "Pomodoro",
                       now: float | None = None) -> str | None:
        work = max(1, int(round(_number(work_min, 25.0) * 60.0)))
        brk = max(1, int(round(_number(break_min, 5.0) * 60.0)))
        return self._add("pomodoro", work, label, now, phase="work",
                         work_s=float(work), break_s=float(brk))

    def start_stopwatch(self, label: str = "", now: float | None = None) -> str | None:
        return self._add("stopwatch", 0, label, now)

    def toggle_pause(self, entry_id: str, now: float | None = None) -> bool:
        entry = self._find(entry_id)
        if entry is None:
            return False
        now = self._now(now)
        self._advance(entry, now)
        entry["paused"] = not entry["paused"]
        entry["_last"] = now
        self._save()
        self._emit(force=True)
        return True

    def cancel(self, entry_id: str) -> bool:
        entry = self._find(entry_id)
        if entry is None:
            return False
        self._items.remove(entry)
        self._save()
        self._emit(force=True)
        return True

    def add_minutes(self, entry_id: str, delta: float,
                    now: float | None = None) -> bool:
        entry = self._find(entry_id)
        if entry is None or entry["kind"] == "stopwatch":
            return False
        now = self._now(now)
        self._advance(entry, now)
        entry["remaining_s"] = max(
            0.0, _number(entry.get("remaining_s")) + _number(delta) * 60.0)
        if entry["remaining_s"] <= 0:
            self._complete(entry, now)
            self._emit(force=True)
            return True
        self._save()
        self._emit(force=True)
        return True

    def clear_finished(self) -> int:
        keep = [e for e in self._items
                if e["kind"] == "stopwatch" or _number(e.get("remaining_s")) > 0]
        removed = len(self._items) - len(keep)
        if not removed:
            return 0
        self._items = keep
        self._save()
        self._emit(force=True)
        return removed

    # ---------------------------------------------------------------- ticks
    def _tick(self, now: float | None = None) -> None:
        try:
            self._run_tick(self._now(now))
        except Exception as exc:
            self._log(f"timers tick failed: {exc}")

    def _run_tick(self, now: float) -> None:
        changed = False
        for entry in list(self._items):
            before = self._signature_of(entry)
            self._advance(entry, now)
            if entry["kind"] != "stopwatch" and _number(entry.get("remaining_s")) <= 0:
                self._complete(entry, now)
                changed = True
                continue
            changed |= self._signature_of(entry) != before
        if changed:
            self._maybe_save(now)
            self._emit()

    def _advance(self, entry: dict, now: float) -> None:
        last = _number(entry.get("_last"), now)
        entry["_last"] = now
        if entry.get("paused"):
            return
        delta = now - last
        if delta <= 0:
            return
        if entry["kind"] == "stopwatch":
            entry["elapsed_s"] = _number(entry.get("elapsed_s")) + delta
        else:
            entry["remaining_s"] = max(
                0.0, _number(entry.get("remaining_s")) - delta)
            entry["elapsed_s"] = _number(entry.get("elapsed_s")) + delta

    def _complete(self, entry: dict, now: float) -> None:
        payload = {
            "id": entry["id"],
            "label": entry.get("label") or "",
            "kind": entry["kind"],
            "phase": entry.get("phase") or "",
        }
        if entry["kind"] == "pomodoro" and entry.get("phase") == "work":
            entry["phase"] = "break"
            entry["duration_s"] = _number(entry.get("break_s"), 300.0)
            entry["remaining_s"] = entry["duration_s"]
            entry["elapsed_s"] = 0.0
            entry["paused"] = False
            entry["_last"] = now
            self._save()
            self.finished.emit(payload)
            return
        self._items.remove(entry)
        self._save()
        self.finished.emit(payload)

    # --------------------------------------------------------------- helpers
    def _add(self, kind: str, duration_s: float, label: str,
             now: float | None, **extra) -> str | None:
        if len(self._items) >= MAX_ACTIVE:
            return None
        entry = {
            "id": uuid.uuid4().hex,
            "label": str(label or "").strip()[:60],
            "kind": kind,
            "duration_s": float(duration_s),
            "remaining_s": float(duration_s),
            "elapsed_s": 0.0,
            "paused": False,
            "phase": "",
            "at": time.time(),
            "_last": self._now(now),
        }
        entry.update(extra)
        self._items.insert(0, entry)
        self._save()
        self._emit(force=True)
        return entry["id"]

    def _find(self, entry_id: str) -> dict | None:
        return next((e for e in self._items if e.get("id") == entry_id), None)

    @staticmethod
    def _now(now: float | None) -> float:
        return time.monotonic() if now is None else float(now)

    @staticmethod
    def _signature_of(entry: dict) -> tuple:
        return (
            round(_number(entry.get("remaining_s")), 3),
            round(_number(entry.get("elapsed_s")), 3),
            bool(entry.get("paused")),
            entry.get("phase") or "",
        )

    def _emit(self, force: bool = False) -> None:
        signature = tuple(
            (e.get("id"),) + self._signature_of(e) for e in self._items)
        if not force and signature == self._signature:
            return
        self._signature = signature
        self.updated.emit(self.entries())

    def _maybe_save(self, now: float) -> None:
        if now - self._last_save < SAVE_EVERY:
            return
        self._last_save = now
        self._save()

    # --------------------------------------------------------------- storage
    def _save(self) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "saved_at": time.time(),
                "items": [{k: v for k, v in e.items() if k != "_last"}
                          for e in self._items],
            }
            tmp = self._json.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._json)
        except Exception as exc:
            self._log(f"timers save failed: {exc}")

    def _load(self) -> None:
        try:
            raw = json.loads(self._json.read_text(encoding="utf-8-sig"))
        except Exception:
            return
        if isinstance(raw, dict):
            items = raw.get("items")
            saved_at = _number(raw.get("saved_at"), 0.0)
        elif isinstance(raw, list):
            items, saved_at = raw, 0.0
        else:
            return
        if not isinstance(items, list):
            return

        offline = max(0.0, time.time() - saved_at) if saved_at > 0 else 0.0
        now = time.monotonic()
        seen: set[str] = set()
        loaded: list[dict] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind")
            if kind not in KINDS:
                continue
            entry_id = str(item.get("id") or uuid.uuid4().hex)
            if entry_id in seen:
                entry_id = uuid.uuid4().hex
            duration = max(0.0, _number(item.get("duration_s")))
            remaining = max(0.0, _number(item.get("remaining_s"), duration))
            elapsed = max(0.0, _number(item.get("elapsed_s")))
            paused = bool(item.get("paused"))
            phase = str(item.get("phase") or "")
            if kind != "stopwatch" and duration <= 0:
                continue
            if kind == "pomodoro" and phase not in ("work", "break"):
                phase = "work"
            # Countdowns keep running while the app is closed; expired ones go.
            if kind != "stopwatch" and not paused and offline > 0:
                remaining -= offline
            if kind != "stopwatch" and remaining <= 0:
                continue
            entry = {
                "id": entry_id,
                "label": str(item.get("label") or "")[:60],
                "kind": kind,
                "duration_s": duration,
                "remaining_s": remaining,
                "elapsed_s": elapsed,
                "paused": paused,
                "phase": phase if kind == "pomodoro" else "",
                "at": _number(item.get("at")),
                "_last": now,
            }
            if kind == "pomodoro":
                entry["work_s"] = max(1.0, _number(item.get("work_s"), duration))
                entry["break_s"] = max(1.0, _number(item.get("break_s"), 300.0))
            seen.add(entry_id)
            loaded.append(entry)

        loaded.sort(key=lambda e: e["at"], reverse=True)
        self._items = loaded[:MAX_ACTIVE]
