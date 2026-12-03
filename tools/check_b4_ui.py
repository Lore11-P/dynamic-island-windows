"""Self-check for the B4 UI: quotas, calendar events and approvals."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_CHECK_DATA = Path(tempfile.gettempdir()) / "dynamic_island_b4_check"
_CHECK_DATA.mkdir(parents=True, exist_ok=True)
os.environ["APPDATA"] = str(_CHECK_DATA)
os.environ["XDG_CONFIG_HOME"] = str(_CHECK_DATA)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from dynamic_island import config, i18n, theme  # noqa: E402
from dynamic_island import shelf as _shelf  # noqa: E402
from dynamic_island.providers import hub as hub_module  # noqa: E402
from dynamic_island.providers.hub import Hub  # noqa: E402
from dynamic_island.ui import settings  # noqa: E402
from dynamic_island.ui.approvals import ApprovalsDialog  # noqa: E402
from dynamic_island.ui.island import MAX_CARD_H, TOP, WINDOW_H, Island  # noqa: E402

_shelf.prepare_temp_shelf = lambda: None

CFG = dict(config.DEFAULT_CONFIG)


def _island(cfg: dict | None = None) -> tuple[Hub, Island]:
    cfg = dict(cfg or CFG)
    hub = Hub(cfg, demo=True)
    island = Island(hub, cfg, demo=True)
    return hub, island


def _close_island(island: Island) -> None:
    dialog = getattr(island, "_approvals_dialog", None)
    if dialog is not None:
        try:
            dialog.close()
        except RuntimeError:
            pass
        island._approvals_dialog = None
    island._timer.stop()
    island._cursor_timer.stop()
    island._outside_timer.stop()
    island.close()
    QApplication.processEvents()


def _quota(provider: str, label: str, percent: float) -> dict:
    return {"provider": provider, "label": label, "percent": percent,
            "detail": "piano plus", "reset_at": None,
            "tone": "crit" if percent >= 90 else "warn" if percent >= 70 else "ok"}


def _event(index: int, join: bool = False) -> dict:
    return {"id": f"ev-{index}", "title": f"Evento {index}",
            "start": int(time.time()) + (index + 1) * 1800,
            "end": int(time.time()) + (index + 1) * 1800 + 900,
            "all_day": False, "location": "",
            "join_url": "https://meet.example.com/x" if join else "",
            "calendar": "Lavoro"}


def check_demo() -> None:
    hub = Hub(dict(CFG), demo=True)
    assert hub.quotas and len(hub.quotas) >= 3, hub.quotas
    providers = {item["provider"] for item in hub.quotas}
    assert {"Codex", "Claude"} <= providers, providers
    assert any(item["label"] == "5h" for item in hub.quotas)
    assert any(item["label"] == "Settimana" for item in hub.quotas)
    assert len(hub.calendar) == 2, hub.calendar
    assert sum(1 for item in hub.calendar if item.get("join_url")) == 1
    assert hub.calendar_error is None
    assert len(hub.approvals) == 1, hub.approvals
    assert hub.quotas_count() == len(hub.quotas)
    assert hub.approvals_count() == 1
    for provider in (hub.quotas_provider, hub.calendar_provider,
                     hub.approvals_provider):
        assert provider is None, "demo mode must not start providers"
    print("demo quotas/calendar/approvals ok")


def check_payloads() -> None:
    hub = Hub(dict(CFG), demo=True)
    changed: list[int] = []
    hub.changed.connect(lambda: changed.append(1))

    hub._on_quotas({"items": [_quota("P", f"L{i}", i * 10) for i in range(8)]})
    assert len(hub.quotas) == 6, hub.quotas
    assert changed, "quotas did not emit changed"
    hub._on_quotas(None)
    assert hub.quotas == []
    hub._on_quotas({"items": [None, "bad", _quota("P", "ok", 10)]})
    assert len(hub.quotas) == 1

    hub.cfg["max_calendar_rows"] = 3
    hub._on_calendar({"items": [_event(i) for i in range(5)],
                      "error": "Calendario non disponibile"})
    assert len(hub.calendar) == 3, hub.calendar
    assert hub.calendar_error == "Calendario non disponibile"
    hub._on_calendar({"items": [], "error": None})
    assert hub.calendar == [] and hub.calendar_error is None
    print("quota/calendar payload store and cap ok")


def check_approval_signal() -> None:
    hub = Hub(dict(CFG), demo=True)
    hub._approvals_primed = False
    hub._approvals_count = 0
    hub.approvals = []
    requested: list[int] = []
    notices: list[dict] = []
    hub.approval_requested.connect(lambda: requested.append(1))
    hub.notify.connect(notices.append)

    hub._on_approvals([])
    assert requested == [], "empty payload must not request approval"
    first = {"id": "a1", "source": "claude", "tool": "Bash",
             "summary": "npm test", "created": time.time(), "timeout_s": 240}
    hub._on_approvals([first])
    assert len(requested) == 1, requested
    assert notices[-1]["kind"] == "approval", notices[-1]
    assert notices[-1]["title"] == i18n.t("Approvazione richiesta")
    assert notices[-1]["subtitle"].startswith("Bash \u00b7 npm test")
    hub._on_approvals([first])
    assert len(requested) == 1, "same pending list must not re-request"
    hub._on_approvals([])
    hub._on_approvals([dict(first, id="a2")])
    assert len(requested) == 2, requested

    # A provider that starts with pending items primes one alert.
    fresh = Hub(dict(CFG), demo=True)
    fresh._approvals_primed = False
    fresh._approvals_count = 0
    primed: list[int] = []
    fresh.approval_requested.connect(lambda: primed.append(1))
    fresh._on_approvals([first])
    fresh._on_approvals([first])
    assert len(primed) == 1, primed

    hub._on_approvals([dict(first, id=f"cap-{i}") for i in range(7)])
    assert len(hub.approvals) <= 5, hub.approvals
    print("approval_requested 0->n edges, priming and cap ok")


def check_hook_wrapper() -> None:
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        previous = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = str(tmp / "claude")
        try:
            hub = Hub(dict(CFG), demo=True)
            ok, message = hub.install_claude_hook()
            assert ok is True, message
            assert "settings.json" in message, message
            settings_file = tmp / "claude" / "settings.json"
            assert settings_file.is_file(), "installer did not write the temp settings"
            payload = settings_file.read_text(encoding="utf-8")
            assert "claude_approval_hook.py" in payload

            settings_file.write_text("{", encoding="utf-8")
            ok, message = hub.install_claude_hook()
            assert ok is False and message, (ok, message)
            assert settings_file.read_text(encoding="utf-8") == "{"
        finally:
            if previous is None:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = previous
    print("install_claude_hook wrapper returns a status without crashing ok")


def check_helpers() -> None:
    hub = Hub(dict(CFG), demo=True)

    class _Provider:
        def __init__(self):
            self.calls: list[tuple] = []

        def resolve(self, request_id, allow):
            self.calls.append((request_id, allow))
            return request_id == "ok"

        def deny_all(self):
            self.calls.append(("all", None))
            return 3

    provider = _Provider()
    hub.approvals_provider = provider
    assert hub.resolve_approval("ok", True) is True
    assert hub.resolve_approval("missing", False) is False
    assert provider.calls[:2] == [("ok", True), ("missing", False)]
    assert hub.deny_all_approvals() == 3
    hub.approvals_provider = None
    hub.demo = False
    assert hub.resolve_approval("ok", True) is False
    assert hub.deny_all_approvals() == 0

    demo_hub = Hub(dict(CFG), demo=True)
    assert demo_hub.approvals
    demo_id = demo_hub.approvals[0]["id"]
    assert demo_hub.resolve_approval(demo_id, True) is True
    assert demo_hub.approvals == []
    demo_hub.approvals = [{"id": "x"}, {"id": "y"}]
    assert demo_hub.deny_all_approvals() == 2
    assert demo_hub.approvals == []

    opened: list[str] = []
    original = hub_module.platform.open_url
    hub_module.platform.open_url = opened.append
    try:
        assert hub.calendar_join({"join_url": "https://meet.example.com/a"}) is True
        assert opened == ["https://meet.example.com/a"], opened
        assert hub.calendar_join({"join_url": "file:///etc/passwd"}) is False
        assert hub.calendar_join({}) is False
        assert len(opened) == 1
    finally:
        hub_module.platform.open_url = original
    print("resolve/deny/join helpers ok")


def check_provider_gating() -> None:
    off = {key: False for key in (
        "show_downloads", "show_steam", "show_agents", "show_external_agents",
        "show_workmap", "show_bluetooth", "show_opencode", "show_system",
        "show_processes", "show_weather", "show_clipboard", "show_timers",
        "show_lyrics", "show_battery", "show_volume_hud", "show_notifications",
    )}
    cfg = dict(CFG)
    cfg.update(off)
    cfg.update({"show_quotas": True, "show_calendar_events": True,
                "show_approvals": True, "approvals_port": 0,
                "calendar_ics": ""})
    hub = Hub(cfg)
    try:
        from dynamic_island.providers.approvals import ApprovalProvider
        from dynamic_island.providers.calendar import CalendarProvider
        from dynamic_island.providers.quotas import QuotasProvider

        assert isinstance(hub.quotas_provider, QuotasProvider)
        assert isinstance(hub.calendar_provider, CalendarProvider)
        assert isinstance(hub.approvals_provider, ApprovalProvider)
        for provider in (hub.quotas_provider, hub.calendar_provider,
                         hub.approvals_provider):
            assert provider in hub._providers
    finally:
        hub.stop()

    cfg = dict(CFG)
    cfg.update(off)
    cfg.update({"show_quotas": False, "show_calendar_events": False,
                "show_approvals": False})
    hub = Hub(cfg)
    try:
        assert hub.quotas_provider is None
        assert hub.calendar_provider is None
        assert hub.approvals_provider is None
        assert hub.quotas == [] and hub.calendar == [] and hub.approvals == []
    finally:
        hub.stop()
    print("provider creation follows the three config toggles ok")


def check_layout() -> None:
    hub, island = _island()
    try:
        hub.quotas = [_quota("Codex", "5h", 42), _quota("Codex", "Settimana", 12.5),
                      _quota("Claude", "contesto", 68), _quota("Cursor", "quota", 91),
                      _quota("Extra", "A", 30), _quota("Extra", "B", 75)]
        hub.calendar = [_event(0, join=True), _event(1), _event(2)]
        hub.files = [
            {"path": f"C:/b4-{i}.txt", "name": f"b4-{i}.txt", "exists": True,
             "is_dir": False, "ext": "TXT", "size": 1024}
            for i in range(4)
        ]
        hub.battery = {"percent": 72, "plugged": False, "charging": False}
        hub.approvals = [{"id": "x", "source": "claude", "tool": "Bash",
                          "summary": "test", "created": time.time(),
                          "timeout_s": 240}]
        island._calendar_rows = lambda: 6

        blocks, height, width = island._layout()
        assert height <= MAX_CARD_H, (height, MAX_CARD_H)
        assert TOP + height <= WINDOW_H, (TOP, height, WINDOW_H)
        assert all(rect.bottom() <= height + 0.01 for _kind, rect, *_rest in blocks)
        assert width <= 1400, width
        kinds = {block[0] for block in blocks}
        assert {"clock", "calendar", "calendar_events", "weather", "uptime",
                "links", "file_header", "file_rows", "sys_battery",
                "qa_header", "qa_rows", "approvals_link"} <= kinds, kinds
        events = next(block[2] for block in blocks if block[0] == "calendar_events")
        assert len(events) == 3, events
        files = next(block[2] for block in blocks if block[0] == "file_rows")
        assert 1 <= len(files) < 4, files
        print(f"worst-case layout fits: height={height:.0f} "
              f"files={len(files)} events={len(events)}")

        island.cfg["max_calendar_rows"] = 6
        hub.calendar = [_event(i, join=(i == 0)) for i in range(6)]
        _blocks, tall, _width = island._layout()
        assert tall <= MAX_CARD_H, (tall, MAX_CARD_H)
        print(f"six events still fit: height={tall:.0f}")

        hub.calendar = [_event(0)]
        hub.cfg["show_quotas"] = False
        hub.cfg["show_approvals"] = False
        kinds = {block[0] for block in island._layout()[0]}
        assert "qa_header" not in kinds and "qa_rows" not in kinds
        assert "approvals_link" not in kinds

        # A full right column (system, OpenCode, six quotas, Bluetooth) also
        # stays within MAX_CARD_H; quota rows are the last thing trimmed.
        hub.cfg["show_quotas"] = True
        hub.cfg["show_approvals"] = True
        hub.system = {"cpu_name": "CPU", "cpu": 10, "ram": 20, "gpu": 0,
                      "ram_used": 1, "ram_total": 2, "disk": 50,
                      "disk_total": 100, "disk_free": 50, "uptime": 100}
        hub.opencode_usage = {"go": {
            "rolling": {"percent": 10}, "weekly": {"percent": 20},
            "monthly": {"percent": 30},
        }}
        hub.bluetooth = [
            {"id": "b1", "name": "Cuffie", "connected": True, "category": "Audio"},
            {"id": "b2", "name": "Mouse", "connected": True, "category": "Mouse"},
        ]
        hub.bluetooth_radio = "On"
        hub.quotas = [_quota("P", f"L{i}", i * 10) for i in range(6)]
        blocks, full, _width = island._layout()
        assert full <= MAX_CARD_H, (full, MAX_CARD_H)
        kinds = {block[0] for block in blocks}
        assert {"qa_rows", "approvals_link", "bt_rows"} <= kinds, kinds
        assert "oc_rows" not in kinds, "OpenCode block duplicates quota content"
        assert {"calendar_events", "weather", "links", "file_rows"} <= kinds, kinds
        qa_block = next(block for block in blocks if block[0] == "qa_rows")
        assert len(qa_block[2]) == 6, qa_block[2]
        print(f"full right column fits: height={full:.0f}")
    finally:
        _close_island(island)
    print("quota rows and approval link layout ok")


def check_render() -> None:
    hub, island = _island()
    try:
        hub.calendar = [_event(0, join=True), _event(1), _event(2)]
        hub.files = [
            {"path": f"C:/b4-{i}.txt", "name": f"b4-{i}.txt", "exists": True,
             "is_dir": False, "ext": "TXT", "size": 1024}
            for i in range(4)
        ]
        hub.battery = {"percent": 50, "plugged": False, "charging": False}
        island._calendar_rows = lambda: 6
        island._expanded = True
        for name in ("notte", "chiaro"):
            theme.apply(name)
            island._snap_geometry()
            island.fade.snap(1.0)
            island.expand.snap(1.0)
            island.icons.snap(0.0)
            island._prev_mode = None
            image = QImage(island.width(), island.height(), QImage.Format.Format_ARGB32)
            image.fill(0)
            island.render(image)
            assert not image.isNull()
            assert any(image.pixelColor(x, 60).alpha() > 0
                       for x in range(20, island.width() - 20, 40)), name
        hits = [action for _rect, action in island._row_hits]
        join_hits = [action for action in hits if action.startswith("calendar_join:")]
        assert join_hits, hits
        joined: list[dict] = []
        hub.calendar_join = lambda item: joined.append(item) or True
        island._do(join_hits[0])
        assert joined and joined[0].get("join_url"), joined
        opened: list[int] = []
        island.open_approvals = lambda *a, **k: opened.append(1)
        island._do("approvals:open")
        assert opened == [1]
        theme.apply("notte")
    finally:
        _close_island(island)
        theme.apply("notte")
    print("notte/chiaro render ok")


def check_dialog_and_island_hook() -> None:
    hub = Hub(dict(CFG), demo=True)
    hub.approvals = [
        {"id": "a1", "source": "claude", "tool": "Bash", "summary": "npm test",
         "created": time.time() - 10, "timeout_s": 240},
        {"id": "a2", "source": "opencode", "tool": "Write", "summary": "src/a.py",
         "created": time.time() - 3, "timeout_s": 180},
    ]
    calls: list[tuple] = []
    hub.resolve_approval = lambda rid, allow: calls.append((rid, allow)) or True
    hub.deny_all_approvals = lambda: calls.append(("all", None)) or 2

    dialog = ApprovalsDialog(hub)
    try:
        assert dialog.testAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        assert dialog.isModal() is False
        assert dialog.list.count() == 2, dialog.list.count()
        assert dialog.allow_button.text() == i18n.t("Consenti")
        assert dialog.deny_button.text() == i18n.t("Nega")
        assert dialog.deny_all_button.text() == i18n.t("Nega tutte")
        assert "npm test" in dialog.list.item(0).text()
        assert not dialog.empty.isVisibleTo(dialog)
        assert dialog.list.currentRow() == 0
        assert dialog.allow_button.isEnabled()
        assert "npm test" in dialog.details.toPlainText()

        dialog.list.setCurrentRow(0)
        assert dialog.allow_button.isEnabled()
        dialog._allow()
        assert calls[-1] == ("a1", True), calls
        dialog.list.setCurrentRow(1)
        dialog._deny()
        assert calls[-1] == ("a2", False), calls
        dialog._deny_all()
        assert calls[-1] == ("all", None), calls

        hub.approvals = []
        hub.changed.emit()
        assert dialog.list.count() == 0
        assert dialog.empty.isVisibleTo(dialog)
        assert dialog.deny_all_button.isEnabled() is False
        assert dialog.allow_button.isEnabled() is False
        assert dialog.details.toPlainText() == ""
    finally:
        dialog.close()

    hub.approvals = [dict(hub.approvals[0])] if hub.approvals else [{
        "id": "a3", "source": "claude", "tool": "Bash", "summary": "x",
        "created": time.time(), "timeout_s": 240,
    }]
    island = Island(hub, dict(CFG), demo=True)
    try:
        assert island._approvals_dialog is None
        hub.approval_requested.emit()
        assert island._approvals_dialog is not None
        assert island._approvals_dialog.isModal() is False
        second = island._approvals_dialog
        hub.approval_requested.emit()
        assert island._approvals_dialog is second, "must reuse the open dialog"
    finally:
        if island._approvals_dialog is not None:
            island._approvals_dialog.close()
        _close_island(island)
    print("approvals dialog actions, empty state and island auto-show ok")


def check_dialog_theme_render() -> None:
    for name in ("notte", "chiaro", "vetro"):
        theme.apply(name)
        hub = Hub(dict(CFG), demo=True)
        hub.approvals = [{
            "id": "a1", "source": "claude", "tool": "Bash",
            "summary": "npm test", "details": "npm test\nrm -rf build",
            "cwd": "C:/work", "created": time.time(), "timeout_s": 240,
        }]
        dialog = ApprovalsDialog(hub)
        try:
            dialog.resize(520, 420)
            dialog.show()
            QApplication.processEvents()
            image = QImage(dialog.size(), QImage.Format.Format_ARGB32)
            image.fill(0)
            dialog.render(image)
            assert not image.isNull()
            assert any(image.pixelColor(x, y).alpha() > 0
                       for x in range(5, dialog.width() - 5, 40)
                       for y in range(5, dialog.height() - 5, 40)), name
            assert "QPlainTextEdit" in dialog.details.styleSheet()
        finally:
            dialog.close()
    theme.apply("notte")


def check_dpi_scaling() -> None:
    script = (
        "import os\n"
        "os.environ['QT_QPA_PLATFORM'] = 'offscreen'\n"
        "from PySide6.QtWidgets import QApplication\n"
        "from dynamic_island import config\n"
        "from dynamic_island.providers.hub import Hub\n"
        "from dynamic_island.ui.island import Island, MAX_CARD_H, TOP, WINDOW_H\n"
        "app = QApplication([])\n"
        "cfg = dict(config.DEFAULT_CONFIG)\n"
        "hub = Hub(dict(cfg), demo=True)\n"
        "island = Island(hub, dict(cfg), demo=True)\n"
        "blocks, height, width = island._layout()\n"
        "assert height <= MAX_CARD_H, (height, MAX_CARD_H)\n"
        "assert TOP + height <= WINDOW_H, (TOP, height, WINDOW_H)\n"
        "island._timer.stop(); island._cursor_timer.stop()\n"
        "island._outside_timer.stop(); island.close()\n"
        "print('ok')\n"
    )
    for scale in ("1.25", "1.5"):
        env = dict(os.environ, QT_SCALE_FACTOR=scale, APPDATA=str(_CHECK_DATA),
                   XDG_CONFIG_HOME=str(_CHECK_DATA))
        result = subprocess.run(
            [sys.executable, "-c", script], env=env, cwd=str(ROOT),
            capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, (scale, result.stderr)
        assert "ok" in result.stdout, (scale, result.stdout)
    print("DPI 1.25/1.5 layout ok")


def check_settings() -> None:
    real_is_enabled = settings.autostart.is_enabled
    real_set_enabled = settings.autostart.set_enabled
    real_save = config.save_config
    real_question = QMessageBox.question
    real_information = QMessageBox.information
    real_warning = QMessageBox.warning
    real_open_path = settings.platform.open_path

    class _Hub:
        def __init__(self):
            self.calls = 0
            self.result = (True, "Installato OK")

        def install_claude_hook(self):
            self.calls += 1
            return self.result

    fake_hub = _Hub()
    info: list[str] = []
    warnings: list[str] = []
    opened: list[str] = []
    captured: list[dict] = []
    settings.autostart.is_enabled = lambda: False
    settings.autostart.set_enabled = lambda value: True
    config.save_config = lambda data: captured.append(data)
    QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.Yes
    QMessageBox.information = lambda *a, **k: info.append(a[2])
    QMessageBox.warning = lambda *a, **k: warnings.append(a[2])
    settings.platform.open_path = opened.append
    try:
        cfg = dict(CFG)
        cfg["autostart"] = False
        dialog = settings.SettingsDialog(cfg, hub=fake_hub)
        try:
            for key in ("show_quotas", "show_calendar_events", "show_approvals"):
                assert dialog.panel_checks[key].isEnabled(), key
                assert i18n.t("prossimamente") not in dialog.panel_checks[key].text()
            for widget in (dialog.calendar_ics_edit, dialog.max_calendar_rows,
                           dialog.approvals_port, dialog.approvals_timeout,
                           dialog.hook_button, dialog.scripts_button):
                assert widget.isEnabled(), widget

            dialog.hook_button.click()
            assert fake_hub.calls == 1, fake_hub.calls
            assert info and info[-1] == "Installato OK", info

            fake_hub.result = (False, "boom")
            dialog.hook_button.click()
            assert warnings and warnings[-1] == "boom", warnings

            QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.No
            dialog.hook_button.click()
            assert fake_hub.calls == 2, "cancel must not install"
            QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.Yes

            dialog.scripts_button.click()
            assert opened and opened[-1].endswith("scripts"), opened

            dialog.panel_checks["show_quotas"].setChecked(False)
            dialog.panel_checks["show_calendar_events"].setChecked(False)
            dialog.panel_checks["show_approvals"].setChecked(False)
            dialog.approvals_port.setValue(9999)
            dialog.approvals_timeout.setValue(55)
            dialog.calendar_ics_edit.setText("https://example.com/cal.ics")
            dialog.max_calendar_rows.setValue(5)
            dialog.save()
            assert cfg["show_quotas"] is False
            assert cfg["show_calendar_events"] is False
            assert cfg["show_approvals"] is False
            assert cfg["approvals_port"] == 9999
            assert cfg["approvals_timeout_s"] == 55
            assert cfg["calendar_ics"] == "https://example.com/cal.ics"
            assert cfg["max_calendar_rows"] == 5
            assert captured and captured[-1] is cfg
        finally:
            dialog.close()
    finally:
        settings.autostart.is_enabled = real_is_enabled
        settings.autostart.set_enabled = real_set_enabled
        config.save_config = real_save
        QMessageBox.question = real_question
        QMessageBox.information = real_information
        QMessageBox.warning = real_warning
        settings.platform.open_path = real_open_path
    print("settings B4 controls and hook/scripts buttons ok")


def check_translations() -> None:
    keys = (
        "Quote AI", "Approvazioni", "Approvazioni\u2026", "Consenti", "Nega",
        "Nega tutte", "Approvazione richiesta", "Tutto il giorno",
        "Hook Claude Code", "Porta approvazioni", "Timeout approvazioni",
        "Nessuna richiesta in attesa", "in attesa", "rimasti",
        "Apri cartella script", "Plugin OpenCode",
    )
    for key in keys:
        assert key in i18n.EN, f"missing EN key {key!r}"
    i18n.set_language("en")
    try:
        assert i18n.t("Quote AI") == "AI quotas"
        assert i18n.t("Consenti") == "Allow"
        assert i18n.t("Nega tutte") == "Deny all"
        assert i18n.t("Tutto il giorno") == "All day"
    finally:
        i18n.set_language("it")
    print("B4 translations ok")


def check_approval_paint() -> None:
    hub, island = _island()
    try:
        image = QImage(352, 60, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        island._notification = {
            "kind": "approval", "title": i18n.t("Approvazione richiesta"),
            "subtitle": "Bash \u00b7 npm test", "accent": theme.ACCENT,
        }
        island._notif_start = time.monotonic() - 0.5
        island._notif_dur = 3.0
        island._paint_notification(painter, QRectF(image.rect()))
        painter.end()
        assert any(image.pixelColor(x, 55).alpha() > 0 for x in range(20, 330))
    finally:
        _close_island(island)
        theme.apply("notte")
    print("approval notification card paint ok")


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841
    i18n.set_language("it")
    theme.apply("notte")
    try:
        check_demo()
        check_payloads()
        check_approval_signal()
        check_helpers()
        check_hook_wrapper()
        check_provider_gating()
        check_layout()
        check_render()
        check_dialog_and_island_hook()
        check_dialog_theme_render()
        check_dpi_scaling()
        check_settings()
        check_translations()
        check_approval_paint()
    finally:
        i18n.set_language("it")
        theme.apply("notte")
    print("b4 ui check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
