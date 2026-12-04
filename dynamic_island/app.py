from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

from PySide6.QtCore import QLockFile, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QActionGroup, QColor, QCursor, QGuiApplication, QIcon,
                           QLinearGradient, QPainter, QPen, QPixmap)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import autostart, config, i18n, platform, theme, updater
from .bridge import DownloadBridge
from .i18n import t
from .providers.hub import Hub
from .ui.actions import CaptureActions
from .ui.command import CommandBar, GlobalHotkey, default_commands, format_hotkey
from .ui.island import Island
from .version import __version__

SERVER_NAME = "DynamicIsland"
VERSION_TEXT = f"{config.APP_NAME} v{__version__}"
EXTENSION_DIR = config.resource_path("extension")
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
            elif "--recordwall" in sys.argv[1:]:
                command = b"recordwall"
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
    actions = CaptureActions(hub, island, app,
                             copy_ocr=bool(cfg.get("ocr_copy", False)))

    state = {"intent": True, "fs_hidden": False, "language": i18n.language()}
    hotkey: GlobalHotkey | None = None
    command_bar: CommandBar | None = None
    phone_dialog = None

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
        if island._recordwall_view:
            island.close_recordwall()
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
            elif data == b"recordwall":
                open_recordwall()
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
    actions.tray = tray
    tray.setToolTip(config.APP_NAME + " \u00b7 "
                    + t("cursore in alto al centro per mostrarla"))
    if platform.IS_LINUX and not QSystemTrayIcon.isSystemTrayAvailable():
        _log("tray non disponibile: usa il menu col tasto destro sull'isola")
    menu = QMenu()

    def commands_label() -> str:
        shortcut = str(cfg.get("command_hotkey") or "").strip()
        if hotkey is not None and hotkey.started:
            shortcut = hotkey.hotkey
        label = t("Comandi\u2026")
        return f"{label}\t{format_hotkey(shortcut)}" if shortcut else label

    def start_hotkey() -> bool:
        nonlocal hotkey
        if hotkey is not None:
            if hotkey.reconfigure(cfg):
                return True
            name = str(cfg.get("command_hotkey") or "")
            _log(f"command hotkey {name!r} unavailable; keeping the old one")
            if platform.IS_WINDOWS:
                tray.showMessage(
                    config.APP_NAME,
                    t("Scorciatoia globale non disponibile: {hotkey}").format(
                        hotkey=name),
                )
            return False
        hotkey = GlobalHotkey(cfg, app)
        hotkey.activated.connect(open_commands)
        if not hotkey.start():
            _log(f"command hotkey {hotkey.hotkey!r} unavailable")
            if platform.IS_WINDOWS:
                tray.showMessage(
                    config.APP_NAME,
                    t("Scorciatoia globale non disponibile: {hotkey}").format(
                        hotkey=hotkey.hotkey),
                )
            return False
        return True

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
        if (hotkey is None or hotkey.hotkey != cfg.get("command_hotkey")
                or not hotkey.started):
            start_hotkey()
        actions.copy_ocr = bool(cfg.get("ocr_copy", False))
        act_commands.setText(commands_label())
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

        dialog = SettingsDialog(cfg, hub=hub)
        dialog.saved.connect(apply_settings)
        dialog.exec()

    act_settings = menu.addAction(t("Impostazioni\u2026"))
    act_settings.triggered.connect(open_settings)

    def open_clipboard() -> None:
        from .ui.clipboard import ClipboardDialog

        ClipboardDialog(hub).exec()

    if hub.clipboard_provider is not None:
        act_clipboard = menu.addAction(t("Appunti\u2026"))
        act_clipboard.triggered.connect(open_clipboard)

    def open_timers() -> None:
        from .ui.timers import TimersDialog

        TimersDialog(hub).exec()

    if hub.timers_provider is not None:
        act_timers = menu.addAction(t("Timer\u2026"))
        act_timers.triggered.connect(open_timers)

    def open_notifications() -> None:
        from .ui.notifications import NotificationsDialog

        NotificationsDialog(hub).exec()

    if cfg.get("show_notifications", True):
        act_notifications = menu.addAction(t("Notifiche\u2026"))
        act_notifications.triggered.connect(open_notifications)

    if cfg.get("show_approvals", True):
        def open_approvals() -> None:
            island.open_approvals()

        act_approvals = menu.addAction(t("Approvazioni\u2026"))
        act_approvals.triggered.connect(open_approvals)

        def update_approvals_action() -> None:
            count = island.hub.approvals_count()
            act_approvals.setText(
                f"{t('Approvazioni')} ({count})\u2026" if count
                else t("Approvazioni\u2026"))

        hub.changed.connect(update_approvals_action)
        update_approvals_action()

    def _forget_phone(closed) -> None:
        nonlocal phone_dialog
        if phone_dialog is closed:
            phone_dialog = None

    def open_phone() -> None:
        nonlocal phone_dialog
        if phone_dialog is not None:
            try:
                if phone_dialog.isVisible():
                    phone_dialog.raise_()
                    phone_dialog.activateWindow()
                    return
            except RuntimeError:
                phone_dialog = None
        from .ui.transfer import TransferDialog

        phone_dialog = TransferDialog(hub, island)
        phone_dialog.destroyed.connect(
            lambda *_args, closed=phone_dialog: _forget_phone(closed))
        phone_dialog.show()

    def open_recordwall() -> None:
        if island._focus_mode:
            tray.showMessage(t("Concentrazione attiva"),
                             t("L'isola resta nascosta. Disattivala dal menu della tray."))
            return
        if island._recordwall_view:
            island.close_recordwall()
            return
        show_island()
        island.open_recordwall()

    def _forget_command_bar(bar) -> None:
        nonlocal command_bar
        if command_bar is bar:
            command_bar = None

    def build_commands() -> list[dict]:
        callbacks = {
            "settings": open_settings,
            "map": open_map,
            "clipboard": open_clipboard if hub.clipboard_provider is not None else None,
            "timers": open_timers if hub.timers_provider is not None else None,
            "notifications": (open_notifications
                              if cfg.get("show_notifications", True) else None),
            "screenshot": take_screenshot,
            "record": actions.toggle_recording,
            "phone": open_phone,
            "recordwall": open_recordwall,
        }
        if cfg.get("show_approvals", True):
            callbacks["approvals"] = lambda: island.open_approvals()
        return default_commands(callbacks)

    def take_screenshot() -> None:
        if command_bar is not None:
            try:
                command_bar.close()
            except RuntimeError:
                pass
        actions.screenshot()

    def open_commands() -> None:
        nonlocal command_bar
        if command_bar is not None:
            try:
                if command_bar.isVisible():
                    command_bar.raise_()
                    command_bar.activateWindow()
                    return
            except RuntimeError:
                command_bar = None
        bar = CommandBar(build_commands())
        command_bar = bar
        bar.destroyed.connect(
            lambda *_args, closed=bar: _forget_command_bar(closed))
        bar.open_bar()

    island.screenshot_requested.connect(take_screenshot)
    island.record_requested.connect(actions.toggle_recording)
    island.phone_requested.connect(open_phone)
    island.commands_requested.connect(open_commands)
    island.recordwall_requested.connect(open_recordwall)

    act_screenshot = menu.addAction(t("Screenshot"))
    act_screenshot.triggered.connect(take_screenshot)
    act_record = menu.addAction(t("Registra schermo"))
    act_record.triggered.connect(actions.toggle_recording)

    def update_record_action(active: bool) -> None:
        act_record.setText(
            t("Ferma registrazione") if active else t("Registra schermo"))

    actions.recording_changed.connect(update_record_action)
    act_phone = menu.addAction(t("Telefono\u2026"))
    act_phone.triggered.connect(open_phone)
    act_recordwall = menu.addAction(t("Record Wall\u2026"))
    act_recordwall.triggered.connect(open_recordwall)
    act_commands = menu.addAction(commands_label())
    act_commands.triggered.connect(open_commands)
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
        script = config.resource_path("scripts", "setup_cpu_temp.ps1")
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
    update_state = {"info": None, "checking": False, "notified": False}

    def choose_dialog(title: str, text: str, buttons: list) -> str:
        from .ui.dialogs import style_dialog

        box = QMessageBox(island)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(title)
        box.setText(text)
        made = [(label, box.addButton(label, role)) for label, role in buttons]
        box.setDefaultButton(made[0][1])
        style_dialog(box)
        box.exec()
        clicked = box.clickedButton()
        return next((label for label, button in made if button is clicked), "")

    def _installable(info: dict) -> bool:
        try:
            size = int(info.get("asset_size") or info.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        return bool(info.get("asset_url") and info.get("asset_digest") and size > 0)

    def show_update_available(info: dict) -> None:
        installable = _installable(info)
        text = (t("La versione {version} \u00e8 disponibile. Versione installata: {current}.")
                .format(version=f"v{info.get('version')}", current=VERSION_TEXT))
        text += " " + t("Installer non firmato: Windows pu\u00f2 mostrare un avviso.")
        buttons = [(t("Apri pagina"), QMessageBox.ButtonRole.ActionRole)]
        if installable:
            buttons.append((t("Scarica e installa"),
                            QMessageBox.ButtonRole.AcceptRole))
        buttons.append((t("Annulla"), QMessageBox.ButtonRole.RejectRole))
        choice = choose_dialog(t("Aggiornamenti"), text, buttons)
        if choice == t("Scarica e installa") and installable:
            install_update()
        elif choice == t("Apri pagina"):
            platform.open_url(str(info.get("url") or updater.RELEASES_URL))

    def show_update_latest() -> None:
        choose_dialog(
            t("Aggiornamenti"),
            t("Hai gi\u00e0 l'ultima versione ({current}).").format(current=VERSION_TEXT),
            [("OK", QMessageBox.ButtonRole.AcceptRole)],
        )

    def show_update_failed(info: dict) -> None:
        code = str(info.get("code") or info.get("error") or "")
        if code == "not_found":
            choose_dialog(
                t("Aggiornamenti"),
                t("Nessuna release pubblicata finora."),
                [(t("Chiudi"), QMessageBox.ButtonRole.RejectRole)],
            )
            return
        if code == "rate_limited":
            choose_dialog(
                t("Aggiornamenti"),
                t("Troppe richieste, riprova pi\u00f9 tardi."),
                [(t("Chiudi"), QMessageBox.ButtonRole.RejectRole)],
            )
            return
        if code == "offline":
            choose_dialog(
                t("Aggiornamenti"),
                t("Controlla la connessione."),
                [(t("Chiudi"), QMessageBox.ButtonRole.RejectRole)],
            )
            return
        choice = choose_dialog(
            t("Aggiornamenti"),
            t("Impossibile controllare gli aggiornamenti. Controlla la connessione "
              "o apri la pagina delle release."),
            [
                (t("Apri pagina release"), QMessageBox.ButtonRole.ActionRole),
                (t("Chiudi"), QMessageBox.ButtonRole.RejectRole),
            ],
        )
        if choice == t("Apri pagina release"):
            platform.open_url(str(info.get("url") or updater.RELEASES_URL))

    def set_update_info(info: dict) -> None:
        update_state["info"] = info
        version = str(info.get("version") or "")
        if _installable(info):
            act_update.setText(t("Aggiorna a {version}\u2026").format(
                version=f"v{version}" if version else ""))
        else:
            act_update.setText(t("Apri pagina release"))
        act_update.setVisible(True)
        act_update.setEnabled(True)

    def clear_update_info() -> None:
        update_state["info"] = None
        act_update.setVisible(False)
        act_update.setEnabled(False)

    def install_update() -> None:
        info = update_state.get("info") or {}
        if not _installable(info):
            platform.open_url(str(info.get("url") or updater.RELEASES_URL))
            return
        act_update.setEnabled(False)
        tray.showMessage(
            t("Aggiornamenti"),
            t("Download in corso\u2026 Installer non firmato: Windows pu\u00f2 "
              "mostrare un avviso."),
        )
        dest = Path(tempfile.gettempdir())

        def done(path) -> None:
            act_update.setEnabled(True)
            if path is None:
                tray.showMessage(
                    t("Aggiornamenti"),
                    t("Download non riuscito. Apro la pagina delle release."),
                )
                platform.open_url(str(info.get("url") or updater.RELEASES_URL))
                return
            if platform.IS_WINDOWS:
                try:
                    os.startfile(str(path))
                except Exception:
                    platform.open_path(path)
            else:
                platform.open_path(path)
            tray.showMessage(
                t("Aggiornamenti"),
                t("Installer avviato. Segui le istruzioni per completare "
                  "l'aggiornamento. Installer non firmato: Windows pu\u00f2 "
                  "mostrare un avviso."),
            )

        updater.download_async(info, dest, done)

    def check_updates(manual: bool = True) -> None:
        if update_state["checking"]:
            return
        update_state["checking"] = True
        act_check_updates.setEnabled(False)

        def done(result) -> None:
            result = result or {}
            update_state["checking"] = False
            act_check_updates.setEnabled(True)
            if result.get("available"):
                set_update_info(result)
            else:
                clear_update_info()
            if not manual:
                if result.get("available") and not update_state["notified"]:
                    update_state["notified"] = True
                    tray.showMessage(
                        t("Aggiornamento disponibile"),
                        t("Dynamic Island v{version} \u00e8 disponibile dal menu "
                          "della tray.").format(version=result.get("version")),
                    )
                return
            if result.get("error"):
                show_update_failed(result)
            elif result.get("available"):
                show_update_available(result)
            else:
                show_update_latest()

        updater.check_async(done, use_backoff=not manual)

    act_check_updates = menu.addAction(t("Controlla aggiornamenti\u2026"))
    act_check_updates.triggered.connect(lambda: check_updates(True))
    act_update = menu.addAction(t("Aggiorna a {version}\u2026").format(version=""))
    act_update.setVisible(False)
    act_update.setEnabled(False)
    act_update.triggered.connect(install_update)

    menu.addSeparator()
    act_quit = menu.addAction(t("Esci"))
    act_quit.triggered.connect(app.quit)

    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: toggle_island()
                           if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()
    start_hotkey()

    if not demo and bool(cfg.get("auto_update_check", True)):
        QTimer.singleShot(8000, lambda: check_updates(False))
        try:
            hours = int(cfg.get("update_check_hours", 12))
        except (TypeError, ValueError):
            hours = 12
        update_timer = QTimer(app)
        update_timer.setInterval(max(1, min(168, hours)) * 3600 * 1000)
        update_timer.timeout.connect(lambda: check_updates(False))
        update_timer.start()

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
            if hotkey is not None:
                hotkey.stop()
        except Exception:
            pass
        try:
            actions.shutdown()
        except Exception:
            pass
        try:
            if phone_dialog is not None:
                phone_dialog.close()
        except Exception:
            pass
        try:
            if island._recordwall_controller is not None:
                island._recordwall_controller.stop_playback()
        except Exception:
            pass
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
    if "--recordwall" in sys.argv[1:]:
        QTimer.singleShot(0, open_recordwall)
    app.exec()


if __name__ == "__main__":
    main()



