"""Self-check for themes, dialog styling and the settings dialog. Run offscreen."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLabel  # noqa: E402

from dynamic_island import config, i18n, theme  # noqa: E402
from dynamic_island.ui import settings  # noqa: E402
from dynamic_island.ui.island import Island  # noqa: E402


def _rgba(color) -> tuple[int, int, int, int]:
    return (color.red(), color.green(), color.blue(), color.alpha())


class _OffsetHost:
    """Just the fields Island._offset_y needs."""

    def __init__(self, offset):
        self.cfg = {"top_offset": offset}

    def height(self) -> int:
        return 80


def check_top_offset() -> None:
    geo = QRect(0, 0, 1920, 1080)
    for offset, expected in ((0, 0), (10, 0), (30, 20)):
        result = Island._offset_y(_OffsetHost(offset), geo)
        assert result == expected, f"top_offset={offset}: {result} != {expected}"
    bottom = geo.bottom() - _OffsetHost(0).height() + 1
    result = Island._offset_y(_OffsetHost(99999), geo)
    assert result == bottom, f"huge offset: {result} != {bottom}"
    print("top offset ok")


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841

    theme.apply("notte")
    baseline = {
        name: _rgba(getattr(theme, name))
        for name in ("TEXT", "BG_TOP", "BG_MID", "BG_BOTTOM", "ACCENT")
    }
    assert set(theme.THEMES) == {"notte", "chiaro", "vetro"}
    assert baseline["BG_TOP"] == (24, 24, 27, 255)
    assert baseline["BG_MID"] == (13, 13, 15, 255)
    assert baseline["BG_BOTTOM"] == (7, 7, 9, 255)
    assert baseline["TEXT"] == (237, 237, 237, 255)
    assert baseline["ACCENT"] == (224, 164, 88, 255)

    real_is_enabled = settings.autostart.is_enabled
    real_set_enabled = settings.autostart.set_enabled
    real_save = config.save_config

    try:
        assert theme.apply("notte") == "notte"
        assert theme.active() == "notte"
        assert _rgba(theme.TEXT) == baseline["TEXT"]
        assert _rgba(theme.BG_TOP) == baseline["BG_TOP"]
        print("notte apply/restore ok")

        for name in ("chiaro", "vetro"):
            assert theme.apply(name) == name
            assert theme.active() == name
            assert _rgba(theme.TEXT) != baseline["TEXT"], f"{name}: TEXT unchanged"
            assert _rgba(theme.BG_TOP) != baseline["BG_TOP"], f"{name}: BG_TOP unchanged"
            assert _rgba(theme.BG_MID) != baseline["BG_MID"], f"{name}: BG_MID unchanged"
            assert _rgba(theme.BG_BOTTOM) != baseline["BG_BOTTOM"], f"{name}: BG_BOTTOM unchanged"
            print(f"{name} palette ok")

        assert theme.apply("sconosciuto") == "notte"
        assert theme.active() == "notte"
        assert _rgba(theme.TEXT) == baseline["TEXT"]
        assert _rgba(theme.BG_TOP) == baseline["BG_TOP"]
        assert theme.apply(None) == "notte"
        print("unknown theme fallback ok")

        check_top_offset()

        cfg = dict(config.DEFAULT_CONFIG)
        calls: list[bool] = []
        saved: list[dict] = []
        captured: list[dict] = []
        settings.autostart.is_enabled = lambda: False
        settings.autostart.set_enabled = lambda value: calls.append(bool(value)) or True
        config.save_config = lambda data: captured.append(data)

        dialog = settings.SettingsDialog(cfg)
        assert isinstance(dialog, QDialog)
        assert dialog.windowTitle()
        assert dialog.minimumWidth() >= 420
        assert "background-color" in dialog.styleSheet()
        assert dialog.calendar_ics_edit.property("path") is True
        labels = " ".join(label.text() for label in dialog.findChildren(QLabel))
        assert "riavvio" in labels, "settings does not mention the required restart"
        assert dialog.approvals_timeout.maximum() <= 55

        dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData("chiaro"))
        dialog.language_combo.setCurrentIndex(dialog.language_combo.findData("en"))
        dialog.weather_city_edit.setText("Roma")
        dialog.calendar_ics_edit.setText("https://example.com/cal.ics")
        dialog.auto_hide_combo.setCurrentIndex(dialog.auto_hide_combo.findData(300000))
        dialog.top_offset.setValue(42)
        dialog.notification_rows.setValue(50)
        dialog.auto_update_check.setChecked(False)
        dialog.update_check_hours.setValue(6)
        dialog.panel_checks["show_weather"].setChecked(False)
        dialog.autostart_check.setChecked(True)
        dialog.saved.connect(saved.append)
        dialog.save()

        assert cfg["theme"] == "chiaro", cfg["theme"]
        assert cfg["language"] == "en", cfg["language"]
        assert cfg["weather_city"] == "Roma", cfg["weather_city"]
        assert cfg["calendar_ics"] == "https://example.com/cal.ics"
        assert cfg["auto_hide_ms"] == 300000, cfg["auto_hide_ms"]
        assert cfg["top_offset"] == 42
        assert cfg["notification_rows"] == 50
        assert cfg["show_weather"] is False
        assert cfg["autostart"] is True
        assert cfg["auto_update_check"] is False
        assert cfg["update_check_hours"] == 6
        assert cfg["record_fps"] == 30
        assert captured and captured[0] is cfg
        assert saved and saved[0] == cfg
        assert saved[0]["theme"] == "chiaro"
        assert calls == [True], calls
        print("settings save/signal/autostart ok")
        i18n.set_language("it")  # do not leak the dialog's EN choice into later cases

        empty = settings.SettingsDialog(cfg)
        empty.weather_city_edit.setText("")
        empty.auto_hide_combo.setCurrentIndex(empty.auto_hide_combo.findData(0))
        empty.save()
        assert cfg["weather_city"] == "", cfg["weather_city"]
        assert cfg["auto_hide_ms"] == 0
        print("empty city / Mai ok")

        # Cancel writes nothing and leaves the config untouched.
        cancel_cfg = dict(config.DEFAULT_CONFIG)
        cancel_cfg["autostart"] = False
        before = dict(cancel_cfg)
        writes_before = len(captured)
        dialog = settings.SettingsDialog(cancel_cfg)
        dialog.weather_city_edit.setText("Milano")
        dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData("chiaro"))
        dialog.reject()
        assert cancel_cfg == before
        assert len(captured) == writes_before
        dialog.close()
        print("cancel clean ok")

        # Unknown values are preserved (auto-hide) or fall back to defaults.
        unknown_cfg = dict(config.DEFAULT_CONFIG)
        unknown_cfg.update({"autostart": False, "auto_hide_ms": 45000,
                            "top_offset": "not a number", "record_fps": 99})
        dialog = settings.SettingsDialog(unknown_cfg)
        assert dialog.auto_hide_combo.currentData() == 45000
        assert dialog.top_offset.value() == config.DEFAULT_CONFIG["top_offset"]
        assert dialog.record_fps_combo.currentData() == 30
        dialog.save()
        assert unknown_cfg["auto_hide_ms"] == 45000
        assert unknown_cfg["top_offset"] == config.DEFAULT_CONFIG["top_offset"]
        dialog.close()
        print("unknown values ok")

        # B4 and B5 features are live; no pending controls remain.
        i18n.set_language("it")
        pending_cfg = dict(config.DEFAULT_CONFIG)
        pending_cfg["autostart"] = False
        dialog = settings.SettingsDialog(pending_cfg)
        for key in ("show_quotas", "show_calendar_events", "show_approvals"):
            assert dialog.panel_checks[key].isEnabled(), key
            assert i18n.t("prossimamente") not in dialog.panel_checks[key].text(), key
        for key in ("show_notifications", "show_lyrics",
                    "show_battery", "show_volume_hud"):
            assert dialog.panel_checks[key].isEnabled(), key
            assert i18n.t("prossimamente") not in dialog.panel_checks[key].text(), key
        for widget in (dialog.max_calendar_rows, dialog.calendar_ics_edit,
                       dialog.approvals_port, dialog.approvals_timeout):
            assert widget.isEnabled(), widget
        for widget in (dialog.command_hotkey_edit, dialog.record_fps_combo):
            assert widget.isEnabled(), widget
        assert dialog.command_hotkey_edit.text() == pending_cfg["command_hotkey"]
        assert not settings.PENDING_KEYS
        assert dialog.notification_rows.isEnabled()
        assert dialog.panel_checks["show_weather"].isEnabled()
        assert dialog.panel_checks["show_clipboard"].isEnabled()
        assert dialog.panel_checks["show_timers"].isEnabled()
        assert not dialog.panel_checks["show_clipboard"].isChecked()
        assert dialog.clipboard_max.isEnabled()
        assert "non è cifrata" in dialog.clipboard_disclosure.text()
        dialog.panel_checks["show_clipboard"].setChecked(False)
        dialog.notification_rows.setValue(12)
        dialog.save()
        assert pending_cfg["show_clipboard"] is False
        assert pending_cfg["notification_rows"] == 12
        dialog.close()
        print("pending controls ok")

        # Double save is idempotent: one config write and one signal.
        double_cfg = dict(config.DEFAULT_CONFIG)
        double_cfg["autostart"] = False
        emitted: list[dict] = []
        writes_before = len(captured)
        dialog = settings.SettingsDialog(double_cfg)
        dialog.saved.connect(emitted.append)
        dialog.save()
        dialog.save()
        assert len(emitted) == 1, emitted
        assert len(captured) == writes_before + 1
        dialog.close()
        print("double save ok")

        # English surfaces: title, group labels, theme names, pending suffix.
        i18n.set_language("en")
        en_cfg = dict(config.DEFAULT_CONFIG)
        en_cfg["autostart"] = False
        dialog = settings.SettingsDialog(en_cfg)
        assert dialog.windowTitle() == "Settings"
        assert dialog.panel_checks["show_weather"].text() == "Weather"
        assert dialog.panel_checks["show_notifications"].text() == "Notifications"
        assert dialog.theme_combo.itemText(
            dialog.theme_combo.findData("chiaro")) == "Light"
        dialog.close()
        print("settings EN ok")
    finally:
        settings.autostart.is_enabled = real_is_enabled
        settings.autostart.set_enabled = real_set_enabled
        config.save_config = real_save
        i18n.set_language("it")
        theme.apply("notte")

    assert theme.active() == "notte"
    assert _rgba(theme.TEXT) == baseline["TEXT"]
    print("settings check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
