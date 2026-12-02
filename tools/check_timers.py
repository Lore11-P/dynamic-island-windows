"""Self-check for timers: countdown, Pomodoro, stopwatch, persistence, dialog.

Offscreen only: temp data dirs, injected clocks, no sleep, no network, no real
config or APPDATA writes.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dynamic_island import config, i18n  # noqa: E402
from dynamic_island.providers.hub import Hub  # noqa: E402
from dynamic_island.providers.timers import TimersProvider  # noqa: E402
from dynamic_island.ui.island import (MAX_CARD_H, TOP, WINDOW_H, Island)  # noqa: E402
from dynamic_island.ui.timers import TimersDialog, format_clock, timer_text  # noqa: E402


def _flush_deletes() -> None:
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()


def _make(directory) -> tuple[TimersProvider, list[dict]]:
    provider = TimersProvider(data_dir=directory)
    finished: list[dict] = []
    provider.finished.connect(finished.append)
    return provider, finished


def check_countdown_and_adjust() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider, finished = _make(tmp)
        entry_id = provider.start_countdown(60, "Tea", now=1000.0)
        assert entry_id, "countdown not created"
        entry = provider.entries()[0]
        assert entry["kind"] == "countdown"
        assert entry["remaining_s"] == 60.0
        assert entry["label"] == "Tea"
        assert entry["paused"] is False

        provider._tick(1030.0)
        assert abs(provider.entries()[0]["remaining_s"] - 30.0) < 1e-6

        assert provider.add_minutes(entry_id, 5, now=1030.0)
        assert abs(provider.entries()[0]["remaining_s"] - 330.0) < 1e-6
        assert provider.add_minutes(entry_id, -5, now=1030.0)
        assert abs(provider.entries()[0]["remaining_s"] - 30.0) < 1e-6
        assert not provider.add_minutes("missing", 5)
        assert finished == []
    print("countdown/adjust ok")


def check_pause_resume() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider, _finished = _make(tmp)
        entry_id = provider.start_countdown(60, "Pause", now=0.0)
        provider._tick(10.0)
        assert provider.toggle_pause(entry_id, now=10.0)
        provider._tick(100.0)
        assert provider.entries()[0]["paused"] is True
        assert abs(provider.entries()[0]["remaining_s"] - 50.0) < 1e-6
        assert provider.toggle_pause(entry_id, now=100.0)
        provider._tick(110.0)
        assert abs(provider.entries()[0]["remaining_s"] - 40.0) < 1e-6
        assert not provider.toggle_pause("missing")
    print("pause/resume ok")


def check_finish_once() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider, finished = _make(tmp)
        provider.start_countdown(10, "Done", now=0.0)
        provider._tick(9.0)
        assert finished == []
        provider._tick(10.0)
        assert provider.entries() == []
        assert len(finished) == 1, finished
        assert finished[0]["kind"] == "countdown"
        assert finished[0]["label"] == "Done"
        provider._tick(11.0)
        assert len(finished) == 1, "finish emitted twice"
    print("finish once ok")


def check_pomodoro() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider, finished = _make(tmp)
        provider.start_pomodoro(25, 5, "Focus", now=0.0)
        entry = provider.entries()[0]
        assert entry["kind"] == "pomodoro" and entry["phase"] == "work"
        assert entry["remaining_s"] == 1500.0

        provider._tick(1500.0)
        assert len(finished) == 1 and finished[0]["phase"] == "work", finished
        entry = provider.entries()[0]
        assert entry["phase"] == "break", entry
        assert entry["remaining_s"] == 300.0

        provider._tick(1799.0)
        assert len(finished) == 1, "break finished early"
        provider._tick(1800.0)
        assert len(finished) == 2 and finished[1]["phase"] == "break", finished
        assert provider.entries() == []
    print("pomodoro ok")


def check_stopwatch() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider, finished = _make(tmp)
        provider.start_stopwatch("Focus", now=0.0)
        provider._tick(65.0)
        assert abs(provider.entries()[0]["elapsed_s"] - 65.0) < 1e-6
        provider._tick(70.0)
        assert abs(provider.entries()[0]["elapsed_s"] - 70.0) < 1e-6
        assert finished == [], "stopwatch finished"
        assert not provider.add_minutes(provider.entries()[0]["id"], 5)
    print("stopwatch ok")


def check_limit_and_order() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider, _finished = _make(tmp)
        for index, label in enumerate(("a", "b", "c", "d")):
            assert provider.start_countdown(60, label, now=float(index))
        assert provider.start_countdown(60, "e", now=9.0) is None
        entries = provider.entries()
        assert len(entries) == 4, entries
        assert [e["label"] for e in entries] == ["d", "c", "b", "a"]
    print("limit/order ok")


def check_persistence() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider, _finished = _make(tmp)
        provider.start_countdown(60, "Persist", now=0.0)
        provider._tick(30.0)
        provider.stop()

        reloaded = TimersProvider(data_dir=tmp)
        entries = reloaded.entries()
        assert len(entries) == 1 and entries[0]["kind"] == "countdown", entries
        remaining = entries[0]["remaining_s"]
        assert 29.0 < remaining <= 30.0, remaining
        assert entries[0]["label"] == "Persist"

    with tempfile.TemporaryDirectory() as tmp:
        provider, _finished = _make(tmp)
        provider.start_stopwatch("Elapsed", now=0.0)
        provider._tick(42.0)
        provider.stop()

        reloaded = TimersProvider(data_dir=tmp)
        entries = reloaded.entries()
        assert len(entries) == 1 and entries[0]["kind"] == "stopwatch", entries
        assert abs(entries[0]["elapsed_s"] - 42.0) < 1e-6
    print("persistence ok")


def check_expired_and_corrupt() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "timers.json"
        payload = {
            "saved_at": time.time() - 3600,
            "items": [
                {"id": "expired", "kind": "countdown", "label": "Old",
                 "duration_s": 60, "remaining_s": 10, "elapsed_s": 50,
                 "paused": False, "phase": "", "at": time.time() - 3600},
                {"id": "paused", "kind": "countdown", "label": "Held",
                 "duration_s": 60, "remaining_s": 10, "elapsed_s": 50,
                 "paused": True, "phase": "", "at": time.time() - 3600},
            ],
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
        provider = TimersProvider(data_dir=tmp)
        entries = provider.entries()
        assert len(entries) == 1 and entries[0]["id"] == "paused", entries

        path.write_text("{not json", encoding="utf-8")
        broken = TimersProvider(data_dir=tmp)
        assert broken.entries() == []
        assert broken.start_countdown(5, "After", now=0.0)
        assert len(broken.entries()) == 1
    print("expired/corrupt ok")


class _FakeHub:
    def __init__(self, provider):
        self.timers_provider = provider
        self.timers = provider.entries() if provider is not None else []


def check_dialog() -> None:
    i18n.set_language("it")
    with tempfile.TemporaryDirectory() as tmp:
        provider, _finished = _make(tmp)
        dialog = TimersDialog(_FakeHub(provider))
        try:
            assert dialog.windowTitle() == "Timer"
            assert len(dialog.preset_buttons) == 4
            assert dialog.empty.text() == "Nessun timer attivo"
            assert not dialog.empty.isHidden()
            assert dialog.preset_buttons[0].text() == "5 min"

            dialog.preset_buttons[0].click()
            entries = provider.entries()
            assert len(entries) == 1 and entries[0]["duration_s"] == 300.0, entries
            assert len(dialog._rows) == 1
            assert dialog.empty.isHidden(), "empty state still visible"

            row = dialog._rows[entries[0]["id"]]
            row["pause"].click()
            assert provider.entries()[0]["paused"] is True
            assert row["pause"].text() == "Riprendi"
            row["pause"].click()
            assert row["pause"].text() == "Pausa"

            row["plus"].click()
            assert 599.0 <= provider.entries()[0]["remaining_s"] <= 600.0
            row["minus"].click()
            assert 299.0 <= provider.entries()[0]["remaining_s"] <= 300.0

            dialog._cancel(entries[0]["id"])
            assert provider.entries() == []
            dialog.stopwatch_button.click()
            entries = provider.entries()
            assert entries[0]["kind"] == "stopwatch", entries
            assert not dialog._rows[entries[0]["id"]]["plus"].isEnabled()

            dialog.preset_buttons[1].click()
            assert len(provider.entries()) == 2
            cancel_id = provider.entries()[0]["id"]
            dialog._cancel(cancel_id)
            assert all(e["id"] != cancel_id for e in provider.entries())
        finally:
            dialog.close()
            _flush_deletes()

        empty_hub = _FakeHub(None)
        empty = TimersDialog(empty_hub)
        try:
            assert empty.empty.text() == "Timer non disponibili"
            assert not empty.preset_buttons[0].isEnabled()
            assert not empty.start_button.isEnabled()
        finally:
            empty.close()
            _flush_deletes()
    print("dialog ok")


def check_pomodoro_label() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider, _finished = _make(tmp)
        dialog = TimersDialog(_FakeHub(provider))
        try:
            dialog.label_edit.setText("Studio")
            dialog.pomodoro_button.click()
            entries = provider.entries()
            assert entries and entries[0]["kind"] == "pomodoro", entries
            assert entries[0]["label"] == "Studio", entries[0]["label"]
        finally:
            dialog.close()
            _flush_deletes()
    print("pomodoro label ok")


def check_limit_ui() -> None:
    from dynamic_island.providers.timers import MAX_ACTIVE

    with tempfile.TemporaryDirectory() as tmp:
        provider, _finished = _make(tmp)
        dialog = TimersDialog(_FakeHub(provider))
        try:
            for index in range(MAX_ACTIVE):
                assert provider.start_countdown(60, f"t{index}", now=0.0)
            dialog._refresh()
            controls = dialog.preset_buttons + [
                dialog.start_button, dialog.pomodoro_button, dialog.stopwatch_button]
            assert not any(button.isEnabled() for button in controls), \
                "start controls stay enabled at the limit"
            assert not dialog.limit_label.isHidden()
            assert dialog.limit_label.text() == "Massimo 4 timer attivi"
            provider.cancel(provider.entries()[0]["id"])
            dialog._refresh()
            assert dialog.preset_buttons[0].isEnabled(), \
                "start controls not re-enabled after a timer ended"
            assert dialog.limit_label.isHidden()
        finally:
            dialog.close()
            _flush_deletes()
    print("limit ui ok")


def check_hub_and_island() -> None:
    i18n.set_language("it")
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    hub = Hub(cfg, demo=True)
    seen: list[dict] = []
    hub.notify.connect(seen.append)

    hub._on_timer_finished({"kind": "countdown", "phase": "", "label": "Tea"})
    assert seen[-1]["title"] == "Timer completato", seen[-1]
    hub._on_timer_finished({"kind": "pomodoro", "phase": "work", "label": "P"})
    assert seen[-1]["title"] == "Pomodoro completato", seen[-1]
    hub._on_timer_finished({"kind": "pomodoro", "phase": "break", "label": "P"})
    assert seen[-1]["title"] == "Pausa terminata", seen[-1]

    island = Island(hub, cfg, demo=True)
    try:
        blocks, _height, _width = island._layout()
        links = next((block[2] for block in blocks if block[0] == "links"), [])
        assert "timers:open" in links, "no timer row"
        hub.timers = [
            {"id": "far", "kind": "countdown", "remaining_s": 900, "label": "Far"},
            {"id": "near", "kind": "countdown", "remaining_s": 75, "label": "Near"},
        ]
        assert island._nearest_timer()["id"] == "near"
        assert timer_text(island._nearest_timer()) == "01:15 \u00b7 Near"
        assert format_clock(754) == "12:34"
        hub.timers = [{"id": "p", "kind": "pomodoro", "phase": "break",
                       "remaining_s": 200, "label": "Pomodoro"}]
        assert timer_text(island._nearest_timer()) == "03:20 \u00b7 Pomodoro \u00b7 pausa"
    finally:
        island._timer.stop()
        island._cursor_timer.stop()
        island._outside_timer.stop()
        island.close()
    print("hub/island ok")


def check_overflow() -> None:
    for value in (float("inf"), float("-inf"), float("nan")):
        text = format_clock(value)
        assert isinstance(text, str) and text == "00:00", text
    print("overflow ok")


def check_worst_case_layout() -> None:
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    cfg["show_clipboard"] = True
    cfg["show_timers"] = True
    hub = Hub(cfg, demo=True)
    island = Island(hub, cfg, demo=True)
    try:
        hub.files = [{"path": f"C:/b2-{i}.txt", "name": f"b2-{i}.txt"}
                     for i in range(4)]
        island._calendar_rows = lambda: 6
        blocks, height, _width = island._layout()
        links = next((block[2] for block in blocks if block[0] == "links"), [])
        assert len(links) == 3, links
        assert height <= MAX_CARD_H, (height, MAX_CARD_H)
        assert TOP + height <= WINDOW_H, (TOP + height, WINDOW_H)
    finally:
        island._timer.stop()
        island._cursor_timer.stop()
        island._outside_timer.stop()
        island.close()
    print("worst-case layout ok")


def check_translations() -> None:
    required = (
        "Timer", "Timer\u2026", "Timer completato", "Pomodoro",
        "Pomodoro completato", "Pausa", "Pausa terminata", "pausa", "Lavoro",
        "Riprendi", "Cronometro", "Stopwatch", "Avvia", "Minuti",
        "Etichetta (facoltativa)", "Attivi", "Nessun timer attivo",
        "Massimo 4 timer attivi", "Timer non disponibili",
        "Annulla timer", "5 min", "10 min", "25 min", "45 min",
        "+5 min", "-5 min",
    )
    for key in required:
        assert key in i18n.EN, f"missing EN key {key!r}"
        assert i18n.EN[key].strip(), f"empty EN value for {key!r}"
    i18n.set_language("en")
    try:
        assert i18n.t("Riprendi") == "Resume"
        assert i18n.t("Cronometro") == "Stopwatch"
        assert timer_text({"kind": "pomodoro", "phase": "break",
                           "remaining_s": 100}) == "01:40 \u00b7 Pomodoro \u00b7 break"
    finally:
        i18n.set_language("it")
    print("translations ok")


def main() -> int:
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    check_countdown_and_adjust()
    check_pause_resume()
    check_finish_once()
    check_pomodoro()
    check_stopwatch()
    check_limit_and_order()
    check_persistence()
    check_expired_and_corrupt()
    check_dialog()
    check_pomodoro_label()
    check_limit_ui()
    check_hub_and_island()
    check_overflow()
    check_worst_case_layout()
    check_translations()
    print("timers check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
