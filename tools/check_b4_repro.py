"""B4 bug-tester repro: approvals, quotas and calendar.

Every check asserts the fixed behaviour, so this file fails on the current B4
code and passes once the reported defects are fixed.  Offscreen only; no real
%APPDATA%, no real ~/.claude, no port 8766 and no external network.
"""
from __future__ import annotations

import datetime
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
_TMP = Path(tempfile.mkdtemp(prefix="b4_repro_"))
os.environ["APPDATA"] = str(_TMP)
os.environ["XDG_CONFIG_HOME"] = str(_TMP)
os.environ["CLAUDE_CONFIG_DIR"] = str(_TMP / "claude")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QFontMetrics, QImage, QPainter, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

from dynamic_island import config, i18n, shelf as _shelf, theme  # noqa: E402
from dynamic_island.providers.approvals import ApprovalProvider  # noqa: E402
from dynamic_island.providers.calendar import parse_ics  # noqa: E402
from dynamic_island.providers.hub import Hub  # noqa: E402
from dynamic_island.providers.quotas import QuotasProvider, _window_label  # noqa: E402
from dynamic_island.ui import island as island_module  # noqa: E402
from dynamic_island.ui import settings  # noqa: E402
from dynamic_island.ui.approvals import ApprovalsDialog  # noqa: E402
from dynamic_island.ui.island import Island  # noqa: E402
import claude_approval_hook as hook  # noqa: E402
import install_claude_hook as installer  # noqa: E402

_shelf.prepare_temp_shelf = lambda: None
config.DATA_DIR = _TMP / "data"
CFG = dict(config.DEFAULT_CONFIG)
FROZEN_KEY = "L'installazione dell'hook non \u00e8 disponibile nella build pacchettizzata."


def _our_entries(data: dict) -> list[dict]:
    found = []
    for group in data.get("hooks", {}).get("PreToolUse", []):
        for entry in group.get("hooks", []):
            args = " ".join(str(arg) for arg in entry.get("args") or [])
            if installer.HOOK_NAME in str(entry.get("command") or "") or \
                    installer.HOOK_NAME in args:
                found.append(entry)
    return found


def _hub_island() -> tuple[Hub, Island]:
    hub = Hub(dict(CFG), demo=True)
    return hub, Island(hub, dict(CFG), demo=True)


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


def _texts(widget: QWidget) -> str:
    """Text that a user can see in a dialog, including item tooltips."""
    parts: list[str] = []
    for child in [widget, *widget.findChildren(QWidget)]:
        if child is not widget and not child.isVisibleTo(widget):
            continue
        for name in ("text", "toPlainText", "title", "windowTitle"):
            getter = getattr(child, name, None)
            if callable(getter):
                try:
                    value = getter()
                except Exception:
                    continue
                if isinstance(value, str) and value:
                    parts.append(value)
        tip = getattr(child, "toolTip", None)
        if callable(tip):
            try:
                value = tip()
            except Exception:
                value = ""
            if isinstance(value, str) and value:
                parts.append(value)
    widget_list = getattr(widget, "list", None)
    if widget_list is not None:
        for index in range(widget_list.count()):
            item = widget_list.item(index)
            parts.append(item.text())
            parts.append(item.toolTip())
    return "\n".join(parts)


def _busy_socket() -> tuple[socket.socket, int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    return sock, int(sock.getsockname()[1])


def _discovery_url(folder: Path) -> str:
    text_file = folder / "approvals.url"
    if text_file.is_file():
        return text_file.read_text(encoding="utf-8").strip()
    json_file = folder / "approvals.json"
    if json_file.is_file():
        data = json.loads(json_file.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return str(data.get("url") or data.get("endpoint") or "").strip()
    return ""


def check_hook_payload_has_details() -> None:
    captured: dict = {}

    def fake_decide(payload, **kwargs):
        captured.update(payload)
        return hook.build_output("ask", "captured")

    old_stdin, old_stdout, old_decide = sys.stdin, sys.stdout, hook.decide
    try:
        sys.stdin = io.StringIO(json.dumps({
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "git status\nrm -rf ~"},
            "cwd": "C:/work dir",
        }))
        sys.stdout = io.StringIO()
        hook.decide = fake_decide
        assert hook.main() == 0
    finally:
        hook.decide = old_decide
        sys.stdin, sys.stdout = old_stdin, old_stdout
    details = str(captured.get("details") or "")
    assert details, "hook payload has no details field"
    assert "git status" in details and "rm -rf ~" in details, details
    assert captured.get("cwd") == "C:/work dir", captured.get("cwd")
    assert len(details) <= 1000, len(details)
    write_details = hook.details_of("Write", {"file_path": "a.py", "content": "hello"})
    assert json.loads(write_details) == {"content": "hello", "file_path": "a.py"}
    clipped = hook.details_of("Write", {"content": "x" * 2000})
    assert len(clipped) <= 1000 and clipped.endswith("\u2026"), len(clipped)


def check_dialog_shows_details_and_cwd() -> None:
    hub, _island_obj = _hub_island()
    full = "\n".join(f"line {index}: " + "x" * 70 for index in range(40))
    full += "\nDETAIL_TAIL"
    hub.approvals = [{
        "id": "a1", "source": "claude", "tool": "Bash",
        "summary": "git status", "details": full,
        "cwd": "C:/work dir", "created": time.time(), "timeout_s": 240,
    }]
    dialog = ApprovalsDialog(hub)
    try:
        dialog.show()
        QApplication.processEvents()
        visible = _texts(dialog)
        assert "DETAIL_TAIL" in visible, "dialog does not render full details"
        assert "C:/work dir" in visible, "dialog does not render cwd"
        assert dialog.details.isVisible(), "details pane is not visible"
        assert "DETAIL_TAIL" in dialog.details.toPlainText(), (
            "details must be in the visible pane, not only a tooltip")
        assert "QPlainTextEdit" in dialog.details.styleSheet()
        dialog.details.moveCursor(QTextCursor.MoveOperation.End)
        bar = dialog.details.verticalScrollBar()
        assert bar.maximum() > 0, "details fixture does not overflow"
        bar.setValue(bar.maximum())
        scroll = bar.value()
        cursor = dialog.details.textCursor().position()
        hub.changed.emit()
        dialog._tick()
        QApplication.processEvents()
        assert bar.value() == scroll, "hub tick reset the details scroll"
        assert dialog.details.textCursor().position() == cursor, (
            "hub tick reset the details cursor")
    finally:
        dialog.close()


def check_endpoint_discovery() -> None:
    provider = ApprovalProvider({"approvals_port": 0, "approvals_timeout_s": 2})
    assert provider.start() is True, "loopback server did not start"
    try:
        url = f"http://127.0.0.1:{provider.port}"
        folder = provider.token_path.parent
        assert _discovery_url(folder) == url, (
            f"provider did not publish {url}; found {_discovery_url(folder)!r}")
        discovery = json.loads((folder / "approvals.json").read_text(encoding="utf-8"))
        assert "token" not in discovery, discovery
        request = urllib.request.Request(
            url + "/health", headers={hook.TOKEN_HEADER: provider.token})
        with urllib.request.urlopen(request, timeout=5) as response:
            health = json.loads(response.read().decode("utf-8"))
        assert health.get("ok") is True, health
        bad = urllib.request.Request(
            url + "/health",
            headers={hook.TOKEN_HEADER: provider.token, "Host": "evil.example"})
        try:
            urllib.request.urlopen(bad, timeout=5)
        except urllib.error.HTTPError as exc:
            assert exc.code == 403, exc.code
        else:
            raise AssertionError("DNS-rebinding Host header was accepted")
        old_dir = os.environ.get(hook.DATA_DIR_ENV)
        old_endpoint = os.environ.pop(hook.ENDPOINT_ENV, None)
        old_token = os.environ.pop(hook.TOKEN_ENV, None)
        old_file = os.environ.pop(hook.TOKEN_FILE_ENV, None)
        try:
            os.environ[hook.DATA_DIR_ENV] = str(folder)
            assert hook.endpoint_url() == url, hook.endpoint_url()
            os.environ[hook.ENDPOINT_ENV] = "http://127.0.0.1:9998"
            assert hook.endpoint_url() == "http://127.0.0.1:9998", (
                "env endpoint must win over the discovery file")
        finally:
            if old_dir is None:
                os.environ.pop(hook.DATA_DIR_ENV, None)
            else:
                os.environ[hook.DATA_DIR_ENV] = old_dir
            if old_endpoint is not None:
                os.environ[hook.ENDPOINT_ENV] = old_endpoint
            else:
                os.environ.pop(hook.ENDPOINT_ENV, None)
            if old_token is not None:
                os.environ[hook.TOKEN_ENV] = old_token
            if old_file is not None:
                os.environ[hook.TOKEN_FILE_ENV] = old_file

        # A fixed free port (9999 when available) publishes the same URL.
        old_data = config.DATA_DIR
        config.DATA_DIR = _TMP / "fixed"
        try:
            fixed = ApprovalProvider({"approvals_port": 9999,
                                      "approvals_timeout_s": 2})
            if fixed.start():
                try:
                    assert _discovery_url(fixed.token_path.parent) == \
                        "http://127.0.0.1:9999"
                finally:
                    fixed.stop()
            else:
                print("  (port 9999 busy; fixed-port discovery check skipped)")

            # A failed second instance must not delete the owner's discovery file.
            config.DATA_DIR = _TMP / "owner"
            owner = ApprovalProvider({"approvals_port": 0, "approvals_timeout_s": 2})
            assert owner.start() is True
            try:
                loser = ApprovalProvider({"approvals_port": owner.port,
                                          "approvals_timeout_s": 1})
                assert loser.start() is False
                assert loser.running is False and loser.error
                loser.stop()
                assert (owner.token_path.parent / "approvals.url").is_file(), (
                    "failed instance removed the active discovery file")
            finally:
                owner.stop()
            assert not (owner.token_path.parent / "approvals.url").exists()
        finally:
            config.DATA_DIR = old_data

        plugin_source = (ROOT / "scripts" / "opencode_approval_plugin.js").read_text(
            encoding="utf-8")
        assert "V1-only" in plugin_source and "OpenCode 2.x" in plugin_source
        assert "approvals.url" in plugin_source and "approvals.json" in plugin_source
        assert "DYNAMIC_ISLAND_APPROVAL_URL" in plugin_source

        node = shutil.which("node")
        if not node:
            print("  (node not found; OpenCode plugin endpoint check skipped)")
            return
        probe_url = "http://127.0.0.1:9999"
        folder = _TMP / "plugin"
        folder.mkdir(exist_ok=True)
        (folder / "approvals.token").write_text("test-token", encoding="utf-8")
        (folder / "approvals.url").write_text(probe_url, encoding="utf-8")
        (folder / "approvals.json").write_text(
            json.dumps({"url": probe_url}), encoding="utf-8")
        script = (
            "const mod = await import(process.env.PLUGIN_URL);\n"
            "globalThis.fetch = async (url) => {\n"
            "  console.log('FETCH:' + String(url));\n"
            "  return { ok: true, json: async () => ({decision: 'deny', reason: 'x'}) };\n"
            "};\n"
            "const handler = (await mod.server({directory: 'C:/work'}))['permission.ask'];\n"
            "await handler({type: 'bash', title: 'git status'}, {});\n"
        )
        env = dict(os.environ)
        for key in (hook.ENDPOINT_ENV, hook.TOKEN_ENV, hook.TOKEN_FILE_ENV,
                    hook.BUDGET_ENV):
            env.pop(key, None)
        env["DYNAMIC_ISLAND_DATA_DIR"] = str(folder)
        env["PLUGIN_URL"] = (ROOT / "scripts" / "opencode_approval_plugin.js").as_uri()
        result = subprocess.run(
            [node, "--input-type=module", "-e", script], env=env,
            capture_output=True, text=True, timeout=15, cwd=str(ROOT))
        assert result.returncode == 0, result.stderr
        assert f"FETCH:{probe_url}/request" in result.stdout, result.stdout
        env_override = "http://127.0.0.1:9998"
        env["DYNAMIC_ISLAND_APPROVAL_URL"] = env_override
        result = subprocess.run(
            [node, "--input-type=module", "-e", script], env=env,
            capture_output=True, text=True, timeout=15, cwd=str(ROOT))
        assert result.returncode == 0, result.stderr
        assert f"FETCH:{env_override}/request" in result.stdout, (
            "plugin env endpoint must win over the discovery file: " + result.stdout)
    finally:
        provider.stop()


def check_installer_does_not_block() -> None:
    data: dict = {}
    installer._install_into(data)
    entries = _our_entries(data)
    assert entries, data
    for entry in entries:
        assert entry.get("onFailure") == "continue", entry
        assert installer.HOOK_NAME in " ".join(entry.get("args") or []), entry
        assert installer.HOOK_NAME not in str(entry.get("command") or ""), entry
        assert entry.get("args") == installer.hook_args(), entry
    existing = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{
        "type": "command", "command": str(installer.hook_script()),
        "timeout": 60, "onFailure": "block",
    }]}]}}
    assert installer._install_into(existing) is True
    entry = existing["hooks"]["PreToolUse"][0]["hooks"][0]
    assert entry.get("onFailure") == "continue", entry
    assert entry.get("args") == installer.hook_args(), entry

    duplicate = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": "python", "args": [str(installer.hook_script())]},
        {"type": "command", "command": "python", "args": [str(installer.hook_script())]},
    ]}]}}
    assert installer._install_into(duplicate) is True
    assert len(_our_entries(duplicate)) == 1, duplicate

    folder = _TMP / "pythonw"
    folder.mkdir(exist_ok=True)
    pythonw = folder / "pythonw.exe"
    python = folder / "python.exe"
    pythonw.write_text("", encoding="utf-8")
    python.write_text("", encoding="utf-8")
    assert installer._console_python(pythonw) == python
    assert installer._console_python(python) == python


def check_queue_growth_signals() -> None:
    hub = Hub(dict(CFG), demo=True)
    hub._approvals_primed = False
    hub._approvals_count = 0
    hub.approvals = []
    requested: list[int] = []
    notices: list[dict] = []
    hub.approval_requested.connect(lambda: requested.append(1))
    hub.notify.connect(notices.append)
    first = {"id": "a1", "source": "claude", "tool": "Bash",
             "summary": "one", "created": time.time(), "timeout_s": 240}
    second = dict(first, id="a2", summary="two")
    hub._on_approvals([first])
    hub._on_approvals([first, second])
    assert len(requested) == 2, f"1->2 queue growth emitted {len(requested)} signal(s)"
    assert len(notices) == 2, f"1->2 queue growth emitted {len(notices)} notice(s)"
    assert "two" in notices[-1]["subtitle"], notices[-1]
    hub._on_approvals([first, second])
    assert len(requested) == 2, "unchanged queue must not signal again"
    third = dict(first, id="a3", summary="three")
    hub._on_approvals([first, third])
    assert len(requested) == 3, "same-count replacement must signal"
    assert "three" in notices[-1]["subtitle"], notices[-1]


def check_busy_port_refused() -> None:
    sock, port = _busy_socket()
    provider = ApprovalProvider({"approvals_port": port, "approvals_timeout_s": 1})
    try:
        started = provider.start()
        assert started is False, (
            f"approval server accepted busy port {port} (SO_REUSEADDR)")
    finally:
        provider.stop()
        sock.close()


def check_busy_port_visible() -> None:
    sock, port = _busy_socket()
    provider = ApprovalProvider({"approvals_port": port, "approvals_timeout_s": 1})
    hub = Hub(dict(CFG), demo=True)
    dialog = None
    try:
        assert provider.start() is False, "busy port was accepted"
        assert getattr(provider, "error", ""), "provider does not expose bind error"
        assert provider.running is False, "failed provider claims to be running"
        hub.approvals_provider = provider
        hub._providers = [provider]
        hub.start()
        assert getattr(hub, "approvals_error", ""), "hub does not expose approvals error"
        hub.approvals = []
        dialog = ApprovalsDialog(hub)
        dialog.show()
        QApplication.processEvents()
        assert i18n.t("Approvazioni non disponibili") in _texts(dialog), (
            "empty dialog hides the unavailable approval server")
    finally:
        if dialog is not None:
            dialog.close()
        hub.stop()
        provider.stop()
        sock.close()


def check_calendar_error_visible() -> None:
    hub, island = _hub_island()
    try:
        hub._on_calendar({"items": [], "error": "Calendario non disponibile"})
        assert hub.calendar_error == "Calendario non disponibile"
        blocks, _height, _width = island._layout()
        error_blocks = [block for block in blocks if block[0] == "calendar_error"]
        assert error_blocks and error_blocks[0][1].width() > 0, "no calendar error block"
        island._expanded = True
        island._snap_geometry()
        island.fade.snap(1.0)
        island.expand.snap(1.0)
        island.icons.snap(0.0)
        island._prev_mode = None
        seen: list[str] = []
        original = island._text

        def capture(painter, rect, text, font, color, **kwargs):
            seen.append(str(text))
            return original(painter, rect, text, font, color, **kwargs)

        island._text = capture
        image = QImage(island.width(), island.height(), QImage.Format.Format_ARGB32)
        image.fill(0)
        island.render(image)
        island._text = original
        assert any("Calendario non disponibile" in text for text in seen), (
            f"calendar error not painted ({len(seen)} texts)")
    finally:
        _close_island(island)


def check_summary_wraps() -> None:
    hub, _island_obj = _hub_island()
    summary = "S" * 170 + " SUMMARY_TAIL"
    hub.approvals = [{
        "id": "a1", "source": "claude", "tool": "Bash", "summary": summary,
        "created": time.time(), "timeout_s": 240,
    }]
    dialog = ApprovalsDialog(hub)
    try:
        dialog.show()
        QApplication.processEvents()
        wrapped = dialog.list.wordWrap()
        if not wrapped:
            wrapped = any(label.wordWrap() and "SUMMARY_TAIL" in label.text()
                          for label in dialog.findChildren(QLabel)
                          if label.isVisibleTo(dialog))
        assert wrapped, "long summary is clipped without wrapping"
        entry = dialog.list.item(0)
        rect = dialog.list.visualItemRect(entry)
        assert "SUMMARY_TAIL" in entry.text()
        assert rect.width() <= dialog.list.viewport().width() + 2, (
            f"item is {rect.width()} px wide, viewport {dialog.list.viewport().width()}")
        assert rect.height() > dialog.list.fontMetrics().height() * 2, (
            "unbroken summary did not wrap to multiple lines")
        assert dialog.list.horizontalScrollBar().maximum() <= 4
        assert dialog.list.horizontalScrollBarPolicy() == \
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    finally:
        dialog.close()


def check_activation_only_on_create() -> None:
    original_activate = ApprovalsDialog.activateWindow
    original_raise = ApprovalsDialog.raise_
    activated: list[int] = []
    raised: list[int] = []

    def _activate(self):
        activated.append(1)

    def _raise(self):
        raised.append(1)

    ApprovalsDialog.activateWindow = _activate
    ApprovalsDialog.raise_ = _raise
    hub, island = _hub_island()
    first = reuse = first_raise = reuse_raise = None
    visible = False
    recreated = False
    try:
        island._on_approval_requested()
        dialog = island._approvals_dialog
        visible = bool(dialog is not None and dialog.isVisible())
        first = len(activated)
        first_raise = len(raised)
        activated.clear()
        raised.clear()
        island._on_approval_requested()
        reuse = len(activated)
        reuse_raise = len(raised)
        dialog.close()
        dialog.deleteLater()
        for _ in range(3):
            QApplication.processEvents()
        activated.clear()
        raised.clear()
        island._on_approval_requested()
        recreated = bool(island._approvals_dialog is not None
                         and island._approvals_dialog.isVisible()
                         and len(activated) == 1 and len(raised) == 1)
    finally:
        _close_island(island)
        ApprovalsDialog.activateWindow = original_activate
        ApprovalsDialog.raise_ = original_raise
        QApplication.processEvents()
        del island, hub
    assert visible, "approval dialog did not show"
    assert first == 1 and first_raise == 1, "first open did not activate the dialog"
    assert reuse == 0 and reuse_raise == 0, (
        "visible approval dialog steals focus on a new request")
    assert recreated, "a re-created dialog must activate again"


def check_quota_row_readable() -> None:
    hub, island = _hub_island()
    try:
        hub.quotas = [{
            "provider": "Codex", "label": "Settimana", "percent": 42.0,
            "detail": "piano plus", "reset_at": int(time.time()) + 3600,
            "tone": "ok",
        }]
        blocks, _height, _width = island._layout()
        qa = next(block for block in blocks if block[0] == "qa_rows")
        assert qa[1].height() >= 24.0, f"quota row is only {qa[1].height()} px"
        captured: list[tuple[QRectF, str, object]] = []
        original = island._text
        island._text = lambda p, rect, text, font, color, **kw: captured.append(
            (rect, str(text), font))
        image = QImage(400, 200, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        try:
            island._paint_quota_rows(painter, qa[1], hub.quotas)
        finally:
            painter.end()
            island._text = original
        detail = [entry for entry in captured if "piano plus" in entry[1]]
        assert detail, captured
        rect, _text_value, font = detail[0]
        size = font.pixelSize()
        if size <= 0:
            size = round(font.pointSizeF() * 4 / 3)
        assert rect.height() >= 10.0, f"detail rect is only {rect.height()} px high"
        assert size >= 9, f"detail font is only {size} px"
        assert QFontMetrics(font).height() <= rect.height(), (
            "detail font is taller than its rect")
        assert rect.bottom() <= qa[1].top() + 24.0, "detail overlaps the bar"
        resets = [entry for entry in captured if entry[1].startswith(i18n.t("reset"))]
        assert resets, "reset time is not painted"
        assert not any("0%" in entry[1] for entry in captured)

        six = [{
            "provider": "P", "label": f"L{index}", "percent": index * 10.0,
            "detail": f"row {index}", "reset_at": None, "tone": "ok",
        } for index in range(6)]
        hub.quotas = six
        blocks, _height, _width = island._layout()
        qa6 = next(block for block in blocks if block[0] == "qa_rows")
        assert qa6[1].height() >= 6 * 26.0, qa6[1].height()
        captured.clear()
        island._text = lambda p, r, text, f, color, **kw: captured.append(
            (r, str(text), f))
        image = QImage(400, 240, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        try:
            island._paint_quota_rows(painter, qa6[1], six)
        finally:
            painter.end()
            island._text = original
        assert len([entry for entry in captured if "row " in entry[1]]) == 6
        assert max(entry[0].bottom() for entry in captured) <= qa6[1].bottom(), (
            "quota rows overflow the layout rect")

        no_percent = [{"provider": "Claude", "label": "token oggi",
                       "percent": None, "detail": "1.2k token",
                       "reset_at": None, "tone": "ok"}]
        captured.clear()
        island._text = lambda p, r, text, f, color, **kw: captured.append(
            (r, str(text), f))
        image = QImage(400, 80, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        try:
            island._paint_quota_rows(painter, QRectF(0, 0, 300, 26), no_percent)
        finally:
            painter.end()
            island._text = original
        assert any("1.2k token" in entry[1] for entry in captured)
        assert not any("%" in entry[1] for entry in captured), (
            "a missing percent invented a 0% bar label")
    finally:
        _close_island(island)


def check_english_provider_labels() -> None:
    i18n.set_language("en")
    try:
        window = QuotasProvider._codex_window(
            "secondary", {"used_percent": 12.5, "window_minutes": 10080},
            "plus", None)
        assert window["label"] != "Settimana", window
        assert window["label"] == i18n.t("Settimana") == "Week", window
        assert window["detail"] == "plus plan", window
        assert _window_label(20160) == "14 d"
        cursor = QuotasProvider._cursor_row(
            "usage/quota", json.dumps({"numRequests": 3,
                                       "maxRequestUsage": 10,
                                       "plan": "pro"}))
        assert cursor["percent"] == 30.0, cursor
        assert cursor["detail"] == "3 / 10 \u00b7 pro plan", cursor
        used_only = QuotasProvider._cursor_row(
            "usage/quota", json.dumps({"percent": 10, "used": 5}))
        assert i18n.t("usati") == "used" in used_only["detail"], used_only

        ics = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:x\n"
               "DTSTART:20261202T090000Z\nDTEND:20261202T100000Z\n"
               "END:VEVENT\nEND:VCALENDAR\n")
        parsed = parse_ics(ics)[0]
        assert parsed["calendar"] == i18n.t("Calendario") == "Calendar", parsed
        title = parsed["title"]
        assert title != "Senza titolo", title
        assert title == i18n.t("Senza titolo") == "Untitled", title

        home = _TMP / "claude_home"
        session = home / ".claude" / "projects" / "p" / "s.jsonl"
        session.parent.mkdir(parents=True, exist_ok=True)
        session.write_text(json.dumps({
            "type": "assistant",
            "message": {"model": "m", "usage": {
                "input_tokens": 10, "cache_read_input_tokens": 10,
                "output_tokens": 10}},
        }) + "\n", encoding="utf-8")
        (home / ".claude" / "stats-cache.json").write_text(json.dumps({
            "modelUsage": {"m": {"contextWindow": 1000}}}), encoding="utf-8")
        provider = QuotasProvider({}, home=home, codex_home=_TMP / "missing_codex",
                                  cursor_db=_TMP / "missing.vscdb")
        provider._poll()
        label = provider.payload()["items"][0]["label"]
        assert label != "contesto", label
        assert label == i18n.t("contesto") == "context", label

        home2 = _TMP / "claude_home2"
        (home2 / ".claude").mkdir(parents=True, exist_ok=True)
        (home2 / ".claude" / "stats-cache.json").write_text(json.dumps({
            "dailyModelTokens": [{
                "date": datetime.date.today().isoformat(),
                "tokensByModel": {"m": 100},
            }]}), encoding="utf-8")
        provider2 = QuotasProvider({}, home=home2, codex_home=_TMP / "missing_codex2",
                                   cursor_db=_TMP / "missing.vscdb2")
        provider2._poll()
        label2 = provider2.payload()["items"][0]["label"]
        assert label2 != "token oggi", label2
        assert label2 == i18n.t("token oggi") == "tokens today", label2

        home3 = _TMP / "claude_home3"
        (home3 / ".claude").mkdir(parents=True, exist_ok=True)
        (home3 / ".claude.json").write_text(json.dumps({
            "projects": {"p": {"lastStartTime": 1,
                               "lastTotalInputTokens": 8,
                               "lastTotalOutputTokens": 2}}}), encoding="utf-8")
        provider3 = QuotasProvider({}, home=home3, codex_home=_TMP / "missing_codex3",
                                   cursor_db=_TMP / "missing.vscdb3")
        provider3._poll()
        label3 = provider3.payload()["items"][0]["label"]
        assert label3 == i18n.t("token sessione") == "session tokens", label3
    finally:
        i18n.set_language("it")


def check_frozen_hook_is_disabled() -> None:
    had_frozen = hasattr(sys, "frozen")
    old_frozen = getattr(sys, "frozen", None)
    old_enabled = settings.autostart.is_enabled
    sys.frozen = True
    settings.autostart.is_enabled = lambda: False
    dialog = None
    try:
        hub = Hub(dict(CFG), demo=True)
        ok, message = hub.install_claude_hook()
        assert ok is False, (ok, message)
        assert "SettingsError" not in message, message
        assert "pacchettizzata" in message.lower(), message

        cfg = dict(CFG)
        cfg["autostart"] = False
        dialog = settings.SettingsDialog(cfg, hub=hub)
        assert dialog.hook_button.isEnabled() is False, (
            "frozen build still offers a hook install that always fails")
        assert "pacchettizzata" in _texts(dialog).lower(), _texts(dialog)

        i18n.set_language("en")
        try:
            ok_en, message_en = hub.install_claude_hook()
            assert ok_en is False and message_en == i18n.t(FROZEN_KEY), message_en
            dialog_en = settings.SettingsDialog(cfg, hub=hub)
            try:
                assert dialog_en.hook_button.isEnabled() is False
                assert "packaged build" in _texts(dialog_en).lower()
            finally:
                dialog_en.close()
        finally:
            i18n.set_language("it")
    finally:
        if dialog is not None:
            dialog.close()
        settings.autostart.is_enabled = old_enabled
        if had_frozen:
            sys.frozen = old_frozen
        else:
            try:
                del sys.frozen
            except AttributeError:
                pass


def check_tzid_is_converted() -> None:
    ics = (
        "BEGIN:VCALENDAR\n"
        "BEGIN:VTIMEZONE\nTZID:America/New_York\nBEGIN:STANDARD\n"
        "DTSTART:19701101T020000\nTZOFFSETFROM:-0400\nTZOFFSETTO:-0500\n"
        "TZNAME:EST\nEND:STANDARD\nEND:VTIMEZONE\n"
        "BEGIN:VEVENT\nUID:tz\nSUMMARY:NY\n"
        "DTSTART;TZID=America/New_York:20260115T090000\n"
        "DTEND;TZID=America/New_York:20260115T100000\n"
        "END:VEVENT\nEND:VCALENDAR\n")
    event = parse_ics(ics)[0]
    expected = int(datetime.datetime(
        2026, 1, 15, 14, 0, tzinfo=datetime.timezone.utc).timestamp())
    assert event["start"] == expected, (
        f"TZID ignored: got {event['start']}, expected {expected}")
    windows = (
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:win\nSUMMARY:Windows ID\n"
        "DTSTART;TZID=Eastern Standard Time:20260115T090000\n"
        "DTEND;TZID=Eastern Standard Time:20260115T100000\n"
        "END:VEVENT\nEND:VCALENDAR\n")
    event = parse_ics(windows)[0]
    assert event["start"] == expected, (
        f"Windows TZID ignored: got {event['start']}, expected {expected}")


def check_cache_creation_tokens() -> None:
    home = _TMP / "claude_cache"
    session = home / ".claude" / "projects" / "p" / "s.jsonl"
    session.parent.mkdir(parents=True, exist_ok=True)
    session.write_text(json.dumps({
        "type": "assistant",
        "message": {"model": "m", "usage": {
            "input_tokens": 1000,
            "cache_read_input_tokens": 2000,
            "cache_creation_input_tokens": 999,
            "output_tokens": 500,
        }},
    }) + "\n", encoding="utf-8")
    (home / ".claude" / "stats-cache.json").write_text(json.dumps({
        "modelUsage": {"m": {"contextWindow": 10000}}}), encoding="utf-8")
    provider = QuotasProvider({}, home=home, codex_home=_TMP / "missing_codex3",
                              cursor_db=_TMP / "missing.vscdb3")
    provider._poll()
    item = provider.payload()["items"][0]
    assert item["percent"] == 45.0, item
    assert item["detail"] == "4.5k / 10k token", item


def check_dialog_scroll_is_stable() -> None:
    hub = Hub(dict(CFG), demo=True)
    now = time.time()
    hub.approvals = [{
        "id": f"a{index}", "source": "claude", "tool": "Bash",
        "summary": f"request {index}", "created": now, "timeout_s": 240,
    } for index in range(5)]
    dialog = ApprovalsDialog(hub)
    try:
        dialog.resize(440, 300)
        dialog.show()
        QApplication.processEvents()
        bar = dialog.list.verticalScrollBar()
        assert bar.maximum() > 0, "fixture does not overflow the list"
        bar.setValue(bar.maximum())
        expected = bar.value()
        hub.changed.emit()
        QApplication.processEvents()
        assert bar.value() == expected, (
            f"hub tick reset the scroll from {expected} to {bar.value()}")
        hub.approvals[2]["summary"] = "changed summary"
        hub.changed.emit()
        dialog._refresh()
        dialog._tick()
        QApplication.processEvents()
        assert "changed summary" in dialog.list.item(2).text()
        assert bar.value() == expected, (
            f"summary update reset the scroll from {expected} to {bar.value()}")
    finally:
        dialog.close()


def check_outside_click_guard() -> None:
    hub, island = _hub_island()
    try:
        assert island._dialog_open is False
        island.open_approvals()
        dialog = island._approvals_dialog
        assert dialog is not None
        assert island._dialog_open is True, (
            "approval dialog is not registered as open; inside clicks fade the island")
        island._dialog_enter()
        island._dialog_leave()
        assert island._dialog_open is True, (
            "a modal over the approvals dialog cleared the open guard")
        dialog.close()
        dialog.deleteLater()
        for _ in range(3):
            QApplication.processEvents()
        assert island._dialog_open is False, "_dialog_open leaked after close"
    finally:
        _close_island(island)


def check_calendar_date_prefix() -> None:
    hub, island = _hub_island()
    real_datetime = island_module.datetime
    fixed = datetime.datetime(2026, 12, 3, 10, 0, 0)

    class _FrozenDateTime(real_datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed if tz is None else fixed.replace(tzinfo=tz)

    class _FrozenModule:
        datetime = _FrozenDateTime

    island_module.datetime = _FrozenModule
    try:
        def stamp(event: dict) -> str:
            captured: list[str] = []
            original = island._text
            island._text = lambda p, rect, text, font, color, **kw: captured.append(
                str(text))
            image = QImage(220, 24, QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            try:
                island._paint_calendar_events(
                    painter, QRectF(0, 0, 220, 20), [event],
                    QPointF(0, 0), QPointF(-1, -1))
            finally:
                painter.end()
                island._text = original
            return captured[0] if captured else ""

        def timed(day: datetime.datetime, all_day: bool = False) -> dict:
            start = int(day.timestamp())
            return {
                "id": "ev", "title": "Evento", "start": start,
                "end": start + (86400 if all_day else 3600),
                "all_day": all_day, "location": "", "join_url": "",
                "calendar": "Lavoro",
            }

        tomorrow = datetime.datetime(2026, 12, 4, 9, 0)
        assert stamp(timed(tomorrow)) == f"{i18n.t('Domani')} 09:00"
        later = datetime.datetime(2026, 12, 5, 9, 0)
        later_prefix = f"{i18n.day_name(later.weekday())[:3]} {later.day}"
        assert stamp(timed(later)) == f"{later_prefix} 09:00"
        all_day = datetime.datetime(2026, 12, 6, 0, 0)
        all_day_prefix = f"{i18n.day_name(all_day.weekday())[:3]} {all_day.day}"
        assert stamp(timed(all_day, True)) == (
            f"{all_day_prefix} \u00b7 {i18n.t('Tutto il giorno')}")
        spanning = {
            "id": "span", "title": "Conferenza",
            "start": int(datetime.datetime(2026, 12, 2).timestamp()),
            "end": int(datetime.datetime(2026, 12, 5).timestamp()),
            "all_day": True, "location": "", "join_url": "",
            "calendar": "Lavoro",
        }
        assert stamp(spanning) == (
            f"{i18n.t('In corso')} \u00b7 {i18n.t('Tutto il giorno')}")
    finally:
        island_module.datetime = real_datetime
        _close_island(island)


CHECKS = (
    check_hook_payload_has_details,
    check_dialog_shows_details_and_cwd,
    check_endpoint_discovery,
    check_installer_does_not_block,
    check_queue_growth_signals,
    check_busy_port_refused,
    check_busy_port_visible,
    check_calendar_error_visible,
    check_summary_wraps,
    check_activation_only_on_create,
    check_quota_row_readable,
    check_english_provider_labels,
    check_frozen_hook_is_disabled,
    check_tzid_is_converted,
    check_cache_creation_tokens,
    check_dialog_scroll_is_stable,
    check_outside_click_guard,
    check_calendar_date_prefix,
)


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841
    i18n.set_language("it")
    theme.apply("notte")
    failures = 0
    try:
        for check in CHECKS:
            try:
                check()
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"FAIL {check.__name__}: {exc}")
                traceback.print_exc(limit=2)
            else:
                print(f"PASS {check.__name__}")
    finally:
        i18n.set_language("it")
        theme.apply("notte")
        shutil.rmtree(_TMP, ignore_errors=True)
    if failures:
        print(f"b4 repro: {failures} failure(s)")
        return 1
    print("b4 repro ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
