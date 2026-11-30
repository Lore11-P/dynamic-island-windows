"""Repro probes for the B1 review findings.

Every check states the fixed behaviour. The file is expected to fail on the
current branch and to pass after the B1 fixes. Offscreen only: no tray, no
network, and no write to the real config or the registry.
"""
from __future__ import annotations

import ast
import copy
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_SCALE_FACTOR", "1.25")  # 800x800 offscreen -> 640x640

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPointF, QRectF, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,  # noqa: E402
                               QGroupBox, QLabel, QLineEdit, QPushButton)

from dynamic_island import config, i18n, theme  # noqa: E402
from dynamic_island.providers.weather import WeatherProvider  # noqa: E402
from dynamic_island.ui import settings  # noqa: E402
from dynamic_island.ui.island import Island  # noqa: E402

FAILS: list[str] = []

# Words that are intentionally identical in Italian and English.
ALLOW_SAME = {"Download", "Steam", "OpenCode", "Bluetooth", "Timer", "Volume HUD"}

# User-facing app.py strings that must go through t() in English mode.
APP_STRINGS = (
    "Concentrazione attiva",
    "L'isola resta nascosta. Disattivala dal menu della tray.",
    "L'isola resta nascosta. Riattivala da menu \u2192 Modalit\u00e0 concentrazione.",
    "Impossibile aggiornare l'avvio automatico",
    "La lingua sar\u00e0 applicata completamente al prossimo avvio.",
    "Download completato",
    "Estensione Chrome",
    "Attiva Modalit\u00e0 sviluppatore, scegli \u201cCarica estensione non "
    "pacchettizzata\u201d e seleziona la cartella extension.",
    "Temperatura CPU",
    "Su Linux la temperatura viene letta automaticamente da /sys.",
    "Script di configurazione non trovato.",
    "Configurazione annullata.",
    "Conferma il prompt di Windows: tra qualche secondo compare la temperatura.",
)


def check(name: str, ok: bool, detail: str = "") -> None:
    if not ok:
        FAILS.append(f"{name}: {detail}" if detail else name)


@contextmanager
def settings_env(autostart_state: bool = False, set_ok: bool = True):
    """Patch autostart and config writes for one settings test."""
    old_is = settings.autostart.is_enabled
    old_set = settings.autostart.set_enabled
    old_save = config.save_config
    calls: list[bool] = []
    saves: list[dict] = []
    settings.autostart.is_enabled = lambda: autostart_state
    settings.autostart.set_enabled = lambda value: calls.append(bool(value)) or set_ok
    config.save_config = lambda data: saves.append(dict(data))
    try:
        yield calls, saves
    finally:
        settings.autostart.is_enabled = old_is
        settings.autostart.set_enabled = old_set
        config.save_config = old_save


def _t_constants(path: str | Path) -> set[str]:
    tree = ast.parse(Path(path).read_text(encoding="utf-8-sig"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "t"):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.add(arg.value)
    return found


def _dialog_texts(dialog) -> list[tuple[str, str]]:
    texts: list[tuple[str, str]] = [("title", dialog.windowTitle())]
    for widget in dialog.findChildren(QLabel):
        if widget.text():
            texts.append(("label", widget.text()))
    for widget in dialog.findChildren(QGroupBox):
        texts.append(("group", widget.title()))
    for widget in dialog.findChildren(QPushButton):
        texts.append(("button", widget.text()))
    for widget in dialog.findChildren(QCheckBox):
        texts.append(("check", widget.text()))
    for widget in dialog.findChildren(QLineEdit):
        if widget.placeholderText():
            texts.append(("placeholder", widget.placeholderText()))
    for widget in dialog.findChildren(QComboBox):
        for index in range(widget.count()):
            texts.append(("combo", widget.itemText(index)))
    return texts


def check_settings_english() -> None:
    i18n.set_language("en")
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["language"] = "en"
    cfg["autostart"] = False
    dialog = None
    with settings_env():
        try:
            dialog = settings.SettingsDialog(cfg)
            source_keys = (_t_constants(settings.__file__)
                           | {label for _key, label in settings.PANEL_ITEMS}
                           | {"Notte", "Chiaro", "Vetro"})
            bad = []
            for kind, text in _dialog_texts(dialog):
                if (text in source_keys and i18n.t(text) == text
                        and text not in ALLOW_SAME):
                    bad.append(f"{kind}:{text}")
            bad = list(dict.fromkeys(bad))
            check("settings EN widgets", not bad,
                  f"{len(bad)} untranslated: {bad[:6]}")
            missing = sorted(key for key in _t_constants(settings.__file__)
                             if key not in i18n.EN and key not in ALLOW_SAME)
            check("settings EN literals", not missing,
                  f"missing {len(missing)}: {missing[:6]}")
        finally:
            if dialog is not None:
                dialog.close()
            i18n.set_language("it")


def check_app_english() -> None:
    path = ROOT / "dynamic_island" / "app.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    wrapped: set[int] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "t"):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    wrapped.add(id(arg))
    bare = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and node.value in APP_STRINGS and id(node) not in wrapped):
            bare.append(node.value)
    check("app EN messages", not bare,
          f"{len(bare)} bare literals: {list(dict.fromkeys(bare))[:5]}")
    check("app tooltip translated",
          "cursore in alto al centro per mostrarla" in _t_constants(path),
          "tray tooltip phrase is not passed to t()")
    missing = [key for key in APP_STRINGS if key not in i18n.EN]
    check("app EN table", not missing, f"missing: {missing}")


def _lum(color) -> float:
    def channel(value: float) -> float:
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    return (0.2126 * channel(color.redF()) + 0.7152 * channel(color.greenF())
            + 0.0722 * channel(color.blueF()))


def _contrast(img: QImage, x0: float, y0: float, x1: float, y1: float) -> float:
    low = high = None
    for y in range(int(y0), int(y1) + 1):
        for x in range(int(x0), int(x1) + 1):
            color = img.pixelColor(x, y)
            if color.alpha() < 200:
                continue
            value = _lum(color)
            low = value if low is None or value < low else low
            high = value if high is None or value > high else high
    if low is None:
        return 0.0
    return (high + 0.05) / (low + 0.05)


class _PaintHost:
    """Just the Island paint helpers, without a widget, timers or Hub I/O."""

    _paint_badge = Island._paint_badge
    _paint_map_graph = Island._paint_map_graph
    _map_positions = Island._map_positions
    _file_drag_pixmap = Island._file_drag_pixmap
    _text = Island._text
    _f = Island._f
    _metrics_for = Island._metrics_for

    def __init__(self) -> None:
        self.hub = SimpleNamespace(workmap={})
        self._fonts: dict = {}
        self._metrics: dict = {}
        self._map_pulses: list = []
        self._buttons: list = []
        self._row_hits: list = []


def check_chiaro_text_contrast() -> None:
    theme.apply("chiaro")
    host = _PaintHost()
    try:
        image = QImage(90, 90, QImage.Format.Format_ARGB32)
        image.fill(theme.BG_TOP)
        painter = QPainter(image)
        host._paint_badge(painter, QRectF(10, 10, 50, 50), 3)
        painter.end()
        badge = _contrast(image, 34, 41, 56, 54)

        host.hub.workmap = {"stations": [],
                            "context": {"percent": 50, "tokens": 0}}
        image = QImage(520, 360, QImage.Format.Format_ARGB32)
        image.fill(theme.BG_MID)
        painter = QPainter(image)
        rect = QRectF(10, 10, 500, 340)
        center, _positions = host._map_positions(rect)
        host._paint_map_graph(painter, rect, QPointF(0, 0))
        painter.end()
        workmap = _contrast(image, center.x() - 25, center.y() - 11,
                            center.x() + 25, center.y() + 2)

        pixmap = host._file_drag_pixmap(
            {"name": "report.pdf", "ext": "pdf", "size": 1234})
        drag = _contrast(pixmap.toImage(), 46, 5, 210, 21)

        check("chiaro badge contrast", badge >= 4.5, f"{badge:.2f}:1")
        check("chiaro workmap contrast", workmap >= 4.5, f"{workmap:.2f}:1")
        check("chiaro drag ghost contrast", drag >= 4.5, f"{drag:.2f}:1")
    finally:
        theme.apply("notte")


def _close_modals(keep) -> None:
    for widget in QApplication.topLevelWidgets():
        if widget is not keep and widget.isVisible():
            widget.close()


def check_autostart_failure() -> None:
    i18n.set_language("it")
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    with settings_env(set_ok=False) as (calls, _saves):
        dialog = settings.SettingsDialog(cfg)
        dialog.autostart_check.setChecked(True)
        QTimer.singleShot(0, lambda: _close_modals(dialog))
        dialog.save()
        QApplication.processEvents()
        check("autostart failure not persisted", cfg.get("autostart") is False,
              f"cfg autostart={cfg.get('autostart')!r}, calls={calls}")
        dialog.close()


def check_unknown_values() -> None:
    i18n.set_language("it")
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    cfg["auto_hide_ms"] = 45000
    with settings_env():
        dialog = settings.SettingsDialog(cfg)
        check("unknown auto-hide displayed",
              dialog.auto_hide_combo.currentData() == 45000,
              f"combo shows {dialog.auto_hide_combo.currentData()!r}")
        dialog.save()
        check("unknown auto-hide preserved", cfg["auto_hide_ms"] == 45000,
              f"saved {cfg['auto_hide_ms']!r}")
        dialog.close()

    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    cfg["top_offset"] = "not a number"
    with settings_env():
        dialog = settings.SettingsDialog(cfg)
        check("spin uses default fallback",
              dialog.top_offset.value() == config.DEFAULT_CONFIG["top_offset"],
              f"value {dialog.top_offset.value()!r}, expected "
              f"{config.DEFAULT_CONFIG['top_offset']!r}")
        dialog.close()


def check_layout() -> None:
    i18n.set_language("it")
    cfg = dict(config.DEFAULT_CONFIG)
    cfg["autostart"] = False
    with settings_env() as (_calls, saves):
        dialog = settings.SettingsDialog(cfg)
        dialog.show()
        QApplication.processEvents()
        available = QGuiApplication.primaryScreen().availableGeometry()
        check("settings fits screen",
              dialog.height() <= available.height(),
              f"{dialog.width()}x{dialog.height()} on "
              f"{available.width()}x{available.height()}")
        before = copy.deepcopy(cfg)
        dialog.weather_city_edit.setText("Roma")
        dialog.reject()
        check("cancel is clean", cfg == before and not saves,
              "Cancel changed the config")
        dialog.close()


def check_language_strip() -> None:
    i18n.set_language(" EN ")
    check("language strips whitespace", i18n.language() == "en",
          f"language()={i18n.language()!r}")
    i18n.set_language("it")


def check_weather_language() -> None:
    i18n.set_language("en")
    provider = WeatherProvider({"weather_city": "London", "weather_lat": None,
                                "weather_lon": None})
    seen: list[str] = []

    def fake_json(url: str) -> dict:
        seen.append(url)
        return {"results": [{"latitude": 1.0, "longitude": 2.0, "name": "London"}]}

    provider._get_json = fake_json
    provider._location()
    check("weather geocode language", bool(seen) and "language=en" in seen[0],
          seen[0] if seen else "no geocoding request")
    i18n.set_language("it")


def main() -> int:
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    for probe in (check_settings_english, check_app_english, check_chiaro_text_contrast,
                  check_autostart_failure, check_unknown_values, check_layout,
                  check_language_strip, check_weather_language):
        try:
            probe()
        except Exception as exc:  # keep reporting the remaining probes
            FAILS.append(f"{probe.__name__}: {type(exc).__name__}: {exc}")
    theme.apply("notte")
    i18n.set_language("it")
    if FAILS:
        print(f"check_b1_repro: {len(FAILS)} failure(s)")
        for failure in FAILS:
            print(" -", failure)
        return 1
    print("check_b1_repro ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
