from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QLockFile, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QActionGroup, QColor, QCursor, QGuiApplication, QIcon,
                           QLinearGradient, QPainter, QPen, QPixmap)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import autostart, config, i18n, platform, theme
from .bridge import DownloadBridge
from .i18n import t
from .providers.hub import Hub
from .ui.island import Island

SERVER_NAME = "DynamicIsland"
EXTENSION_DIR = Path(__file__).resolve().parent.parent / "extension"
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4


def _setup_logging() -> None:
    config.ensure_data_dir()
    try:
        logging.basicConfig(
            filename=str(config.LOG_PATH),
            filemode="a",
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
            encoding="utf-8",
        )
    except Exception:
        pass

    def hook(exc_type, exc, tb):
        logging.error("Unhandled exception:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))

    sys.excepthook = hook


def _log(msg: str) -> None:
    logging.info(msg)


def _tray_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    rect = QRectF(6, 22, 52, 20)
    grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    grad.setColorAt(0.0, QColor(28, 28, 32))
    grad.setColorAt(1.0, QColor(3, 3, 5))
    p.setPen(QPen(QColor(255, 255, 255, 120), 2.0))
    p.setBrush(grad)
    p.drawRoundedRect(rect, 10, 10)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(theme.ACCENT)
    p.drawEllipse(QPointF(46, 32), 3.2, 3.2)
    p.end()
    return QIcon(pm)


def _fullscreen_state() -> int:
    return 3 if platform.fullscreen_active() else 5


def main() -> None:
    _setup_logging()
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    demo = "--demo" in sys.argv[1:]

    if platform.IS_LINUX and os.environ.get("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_NAME)
    app.setApplicationDisplayName(config.APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if sock.waitForConnected(250):
        try:
            if "--quit" in sys.argv[1:]:
                command = b"quit"
            elif "--map" in sys.argv[1:]:
                command = b"map"
            else:
                command = b"show"
            sock.write(command)
            sock.flush()
            sock.waitForBytesWritten(300)
        except Exception:
            pass
        return

    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    server.listen(SERVER_NAME)

    lock = QLockFile(str(config.DATA_DIR / "island.lock"))
    lock.setStaleLockTime(15000)
    if not lock.tryLock(300):
        _log("another instance holds the lock; exiting")
        return

    cfg = config.load_config()
    i18n.init_from_config(cfg)
    theme.apply(cfg.get("theme") or "notte")
    if cfg.get("autostart", True):
        autostart.ensure()

    hub = Hub(cfg, demo=demo)
    island = Island(hub, cfg, demo=demo)
    hub.set_logger(_log)

    bridge = None
    if not demo and cfg.get("show_downloads", True):
        bridge = DownloadBridge()
        if bridge.start():
            hub.downloads_provider.set_bridge(bridge)
            _log(f"download bridge listening on 127.0.0.1:{bridge.port}")
        else:
            _log("download bridge: port busy, extension progress disabled")
            bridge = None

    hub.start()

    state = {"intent": True, "fs_hidden": False, "language": i18n.language()}

    def show_island() -> None:
        if island._focus_mode:
            tray.showMessage(
                t("Concentrazione attiva"),
                t("L'isola resta nascosta. Disattivala dal menu della tray."),
            )
            return
        state["intent"] = True
        state["fs_hidden"] = False
        island.move_to(island.screen())
        island.reveal()

    def hide_island() -> None:
        state["intent"] = False
        state["fs_hidden"] = False
        island.hide_by_user()

    def open_map() -> None:
        if island._focus_mode:
            tray.showMessage(t("Concentrazione attiva"),
                             t("L'isola resta nascosta. Disattivala dal menu della tray."))
            return
        show_island()
        island._map_view = True
        island._expanded = True
        island._pinned = True
        island.update()

    def toggle_island() -> None:
        if island.isVisible() and state["intent"]:
            hide_island()
        else:
            show_island()

    def handle_connection() -> None:
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            if conn is None:
                continue
            conn.waitForReadyRead(200)
            data = bytes(conn.readAll()).strip()
            _log(f"socket command {data!r}")
            if data == b"show":
                show_island()
            elif data == b"expand":
                if not island._focus_mode:
                    show_island()
                    island._expanded = True
                    island._pinned = True
                    island.update()
            elif data == b"collapse":
                island._expanded = False
                island._pinned = False
                island.update()
            elif data == b"map":
                open_map()
            elif data == b"focus":
                island.set_focus_mode(not island._focus_mode)
            elif data == b"wheel":
                if island.hub.files:
                    island._open_convert_wheel(island.hub.files[0]["path"])
            elif data == b"quit":
                app.quit()
                return
            else:
                toggle_island()
            conn.disconnectFromServer()
            conn.deleteLater()

    server.newConnection.connect(handle_connection)

    island.move_to()
    if cfg.get("focus_mode"):
        island.set_focus_mode(True)
    else:
        island.reveal()

    tray = QSystemTrayIcon(_tray_icon(), app)
    tray.setToolTip(config.APP_NAME + " \u00b7 "
                    + t("cursore in alto al centro per mostrarla"))
    if platform.IS_LINUX and not QSystemTrayIcon.isSystemTrayAvailable():
        _log("tray non disponibile: usa il menu col tasto destro sull'isola")
    menu = QMenu()

    auto_actions: list[tuple[int, object]] = []

    def apply_settings(_saved: dict) -> None:
        language = str(cfg.get("language") or "it")
        theme.apply(cfg.get("theme") or "notte")
        i18n.set_language(language)
        try:
            startup = bool(autostart.is_enabled())
        except Exception:
            startup = bool(cfg.get("autostart"))
        cfg["autostart"] = startup
        act_startup.blockSignals(True)
        act_startup.setChecked(startup)
        act_startup.blockSignals(False)
        current_auto = int(cfg.get("auto_hide_ms", 60000))
        for ms, action in auto_actions:
            action.blockSignals(True)
            action.setChecked(ms == current_auto)
            action.blockSignals(False)
        island.update()
        tray.setIcon(_tray_icon())
        if language != state["language"]:
            tray.showMessage(
                config.APP_NAME,
                t("La lingua sar\u00e0 applicata completamente al prossimo avvio."),
            )
        state["language"] = language

    def open_settings() -> None:
        from .ui.settings import SettingsDialog

        dialog = SettingsDialog(cfg)
        dialog.saved.connect(apply_settings)
        dialog.exec()

    act_settings = menu.addAction(t("Impostazioni\u2026"))
    act_settings.triggered.connect(open_settings)
    menu.addSeparator()

    act_toggle = menu.addAction(t("Mostra / Nascondi"))
    act_toggle.triggered.connect(toggle_island)

    def toggle_expand() -> None:
        if island._focus_mode:
            return
        island._expanded = not island._expanded
        island._pinned = island._expanded
        island.update()

    act_expand = menu.addAction(t("Espandi / Comprimi"))
    act_expand.triggered.connect(toggle_expand)

    act_map = menu.addAction(t("Mappa del lavoro"))
    act_map.triggered.connect(open_map)

    act_focus = menu.addAction(t("Modalit\u00e0 concentrazione"))
    act_focus.setCheckable(True)
    act_focus.setChecked(bool(cfg.get("focus_mode", False)))
    act_focus.toggled.connect(island.set_focus_mode)

    def sync_focus(value: bool) -> None:
        act_focus.blockSignals(True)
        act_focus.setChecked(bool(value))
        act_focus.blockSignals(False)
        cfg["focus_mode"] = bool(value)
        config.save_config(cfg)
        if value:
            tray.showMessage(
                t("Concentrazione attiva"),
                t("L'isola resta nascosta. Riattivala da menu \u2192 Modalit\u00e0 concentrazione."),
            )

    island.focus_changed.connect(sync_focus)

    menu.addSeparator()

    act_fs = menu.addAction(t("Nascondi a schermo intero"))
    act_fs.setCheckable(True)
    act_fs.setChecked(bool(cfg.get("hide_fullscreen", True)))
    act_fs.setEnabled(platform.IS_WINDOWS)
    act_fs.toggled.connect(lambda v: (cfg.__setitem__("hide_fullscreen", bool(v)),
                                      config.save_config(cfg)))

    def set_auto_hide_ms(ms: int) -> None:
        cfg["auto_hide_ms"] = int(ms)
        config.save_config(cfg)
        if island.isVisible():
            island._cancel_auto_hide()
        else:
            island.reveal()

    auto_menu = menu.addMenu(t("Nascondi dopo"))
    auto_group = QActionGroup(auto_menu)
    auto_group.setExclusive(True)
    current_auto = int(cfg.get("auto_hide_ms", 60000))
    for label, ms in ((t("30 secondi"), 30000), (t("1 minuto"), 60000),
                      (t("2 minuti"), 120000), (t("5 minuti"), 300000), (t("Mai"), 0)):
        act = auto_menu.addAction(label)
        act.setCheckable(True)
        act.setChecked(current_auto == ms)
        auto_group.addAction(act)
        auto_actions.append((ms, act))
        act.triggered.connect(lambda checked=False, value=ms: set_auto_hide_ms(value))

    act_startup = menu.addAction(t("Avvia all'accensione"))
    act_startup.setCheckable(True)
    act_startup.setChecked(autostart.is_enabled())

    def set_startup(value: bool) -> None:
        ok = autostart.set_enabled(bool(value))
        if not ok:
            act_startup.setChecked(autostart.is_enabled())
            tray.showMessage(config.APP_NAME,
                             t("Impossibile aggiornare l'avvio automatico"))
            return
        cfg["autostart"] = bool(value)
        config.save_config(cfg)

    act_startup.triggered.connect(set_startup)

    act_move = menu.addAction(t("Sposta sul monitor attivo"))
    act_move.triggered.connect(lambda: island.move_to(QGuiApplication.screenAt(QCursor.pos())))

    act_add = menu.addAction(t("Aggiungi file\u2026"))
    act_add.triggered.connect(island.add_files_dialog)

    act_clear = menu.addAction(t("Svuota file"))
    act_clear.triggered.connect(lambda: hub.shelf.clear())

    act_test = menu.addAction(t("Prova notifica"))
    act_test.triggered.connect(lambda: island.show_notification({
        "kind": "complete",
        "title": t("Download completato"),
        "subtitle": "blender-4.5.1-windows-x64.msi",
        "accent": theme.GREEN,
    }))

    def open_extension_help() -> None:
        platform.open_path(str(EXTENSION_DIR))
        if platform.IS_WINDOWS:
            try:
                subprocess.Popen(
                    ["cmd", "/c", "start", "", "chrome", "chrome://extensions"],
                    creationflags=platform.CREATE_NO_WINDOW,
                )
            except Exception:
                pass
        else:
            for browser in ("google-chrome", "chromium", "microsoft-edge", "brave-browser"):
                try:
                    subprocess.Popen(
                        [browser, "chrome://extensions"],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    break
                except Exception:
                    continue
        tray.showMessage(
            t("Estensione Chrome"),
            t("Attiva Modalit\u00e0 sviluppatore, scegli \u201cCarica estensione non "
              "pacchettizzata\u201d e seleziona la cartella extension."),
        )

    act_ext = menu.addAction(t("Estensione Chrome\u2026"))
    act_ext.triggered.connect(open_extension_help)

    def enable_cpu_temp() -> None:
        if platform.IS_LINUX:
            tray.showMessage(
                t("Temperatura CPU"),
                t("Su Linux la temperatura viene letta automaticamente da /sys."),
            )
            return
        script = Path(__file__).resolve().parent.parent / "scripts" / "setup_cpu_temp.ps1"
        if not script.exists():
            tray.showMessage(t("Temperatura CPU"), t("Script di configurazione non trovato."))
            return
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "powershell.exe",
            f'-NoProfile -ExecutionPolicy Bypass -File "{script}"', None, 1,
        )
        if result <= 32:
            tray.showMessage(t("Temperatura CPU"), t("Configurazione annullata."))
        else:
            tray.showMessage(
                t("Temperatura CPU"),
                t("Conferma il prompt di Windows: tra qualche secondo compare la temperatura."),
            )

    act_cpu = menu.addAction(t("Temperatura CPU\u2026"))
    act_cpu.triggered.connect(enable_cpu_temp)

    menu.addSeparator()
    act_quit = menu.addAction(t("Esci"))
    act_quit.triggered.connect(app.quit)

    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: toggle_island()
                           if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()

    def watch_fullscreen() -> None:
        if not cfg.get("hide_fullscreen", True):
            if state["fs_hidden"]:
                state["fs_hidden"] = False
                if state["intent"]:
                    island.reveal()
            return
        fs = _fullscreen_state() in (QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE)
        if fs and island.isVisible() and not state["fs_hidden"]:
            state["fs_hidden"] = True
            island.hide()
        elif not fs and state["fs_hidden"]:
            state["fs_hidden"] = False
            if state["intent"]:
                island.reveal()

    fs_timer = QTimer(app)
    fs_timer.setInterval(2500)
    fs_timer.timeout.connect(watch_fullscreen)
    fs_timer.start()

    def shutdown() -> None:
        try:
            hub.stop()
        except Exception:
            pass
        if platform.IS_LINUX:
            try:
                hub.shelf.cleanup_temp()
            except Exception:
                pass
        if bridge is not None:
            try:
                bridge.stop()
            except Exception:
                pass
        try:
            server.close()
            QLocalServer.removeServer(SERVER_NAME)
        except Exception:
            pass
        try:
            lock.unlock()
        except Exception:
            pass

    def commit_session(manager) -> None:
        try:
            hub.shelf.cleanup_temp()
        except Exception:
            pass
        try:
            manager.release()
        except Exception:
            pass

    app.commitDataRequest.connect(commit_session)
    app.aboutToQuit.connect(shutdown)
    app.exec()


if __name__ == "__main__":
    main()



