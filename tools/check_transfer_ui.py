"""Self-check for the phone transfer dialog: QR, upload bridge, lifecycle."""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dynamic_island.ui.transfer import TransferDialog  # noqa: E402


def _png() -> bytes:
    image = QImage(32, 32, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFF)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


PNG = _png()


class FakeServer:
    count = 0

    def __init__(self, fail: bool = False):
        FakeServer.count += 1
        self.fail = fail
        self.starts = 0
        self.stops = 0
        self.on_upload = None
        self.left = 300.0
        self.host = "192.168.1.10"
        self.port = 9000 + FakeServer.count
        self.qr_calls = 0
        self.rows = [
            {"name": "foto.jpg", "size": 2048},
            {"name": "note.txt", "size": 12},
        ]

    def start(self) -> bool:
        self.starts += 1
        return not self.fail

    def stop(self) -> None:
        self.stops += 1

    def url(self) -> str:
        return f"http://{self.host}:{self.port}/tok{FakeServer.count}/"

    def addresses(self) -> list[str]:
        return ["192.168.1.10", "10.0.0.5"]

    def set_host(self, host: str) -> None:
        self.host = str(host)

    def qr_png(self) -> bytes:
        self.qr_calls += 1
        return PNG

    def files(self) -> list[dict]:
        return list(self.rows)

    def remaining(self) -> float:
        return self.left


class Factory:
    def __init__(self) -> None:
        self.servers: list[FakeServer] = []
        self.fail = False

    def __call__(self) -> FakeServer:
        server = FakeServer(self.fail)
        self.servers.append(server)
        return server


class FakeHub:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.threads: list[int] = []

    def add_files(self, paths) -> None:
        self.calls.append(list(paths))
        self.threads.append(threading.get_ident())


def main() -> int:
    app = QApplication.instance() or QApplication([])
    main_thread = threading.get_ident()

    # -- first show starts one session, QR and URL are shown -----------------
    factory = Factory()
    hub = FakeHub()
    dialog = TransferDialog(hub, server_factory=factory)
    assert not factory.servers, "server must not start before the dialog is shown"
    dialog.show()
    app.processEvents()

    assert len(factory.servers) == 1
    server = factory.servers[0]
    assert server.starts == 1
    assert server.on_upload is not None
    assert dialog.url_edit.text() == server.url()
    assert dialog.windowModality() != Qt.WindowModality.ApplicationModal, \
        "phone dialog blocks the whole application"
    assert dialog.host_combo.count() >= 2, "host picker has no addresses"
    assert dialog.host_combo.currentText() == "192.168.1.10"
    before_qr = server.qr_calls
    dialog.host_combo.setCurrentIndex(1)
    app.processEvents()
    assert server.host == "10.0.0.5", "host picker did not update the server"
    assert dialog.url_edit.text() == server.url(), "link not regenerated"
    assert server.qr_calls > before_qr, "QR not regenerated for the new host"
    qr = dialog.qr.pixmap()
    assert qr is not None and not qr.isNull(), "QR pixmap is empty"
    assert qr.width() == 220, qr.width()
    assert dialog.file_list.count() == 2
    assert "foto.jpg" in dialog.file_list.item(0).text()
    assert "KB" in dialog.file_list.item(0).text()
    assert dialog.copy_button.isEnabled() and dialog.open_button.isEnabled()

    dialog.copy_button.click()
    app.processEvents()
    assert QApplication.clipboard().text() == server.url()
    assert "copiato" in dialog.status.text().lower()

    # -- uploads hop from the HTTP thread to the GUI thread, exactly once ----
    uploaded = str(Path(os.environ.get("TEMP", ".")) / "from-phone.png")
    worker = threading.Thread(target=lambda: server.on_upload(uploaded))
    worker.start()
    worker.join()
    app.processEvents()

    assert hub.calls == [[uploaded]], hub.calls
    assert hub.threads == [main_thread], "add_files must run on the GUI thread"
    assert "File ricevuto" in dialog.status.text()
    assert "from-phone.png" in dialog.status.text()

    # -- closing stops the server exactly once -------------------------------
    dialog.close()
    dialog._on_host_changed("10.0.0.9")  # late UI callback must be a no-op
    app.processEvents()
    assert server.stops == 1, server.stops

    # -- a late callback from the closed session is ignored ------------------
    server.on_upload(uploaded)
    app.processEvents()
    assert hub.calls == [[uploaded]], hub.calls

    # -- expiry stops the session and offers a restart -----------------------
    factory2 = Factory()
    hub2 = FakeHub()
    dialog2 = TransferDialog(hub2, server_factory=factory2)
    dialog2.show()
    app.processEvents()
    server2 = factory2.servers[0]
    server2.left = 0.0
    dialog2._tick()
    assert server2.stops == 1
    assert "scaduta" in dialog2.status.text().lower()
    assert dialog2.restart_button.isVisible()
    assert not dialog2.copy_button.isEnabled()
    dialog2._tick()
    assert server2.stops == 1, "expiry must not stop twice"

    dialog2.restart_button.click()
    app.processEvents()
    assert len(factory2.servers) == 2
    server3 = factory2.servers[1]
    assert server3.starts == 1
    assert dialog2.url_edit.text() == server3.url()
    assert not dialog2.restart_button.isVisible()
    assert dialog2.copy_button.isEnabled()
    assert server2.stops == 1

    # -- an old session cannot deliver into the restarted one ----------------
    server2.on_upload(uploaded)
    app.processEvents()
    assert hub2.calls == [], hub2.calls
    server3.on_upload(uploaded)
    app.processEvents()
    assert hub2.calls == [[uploaded]], hub2.calls

    dialog2.reject()  # Esc path: done() must stop the new session
    app.processEvents()
    assert server3.stops == 1, server3.stops
    server3.on_upload(uploaded)
    app.processEvents()
    assert hub2.calls == [[uploaded]], hub2.calls

    # -- start failure: clear error, disabled UI, restart can recover --------
    factory3 = Factory()
    factory3.fail = True
    dialog3 = TransferDialog(FakeHub(), server_factory=factory3)
    dialog3.show()
    app.processEvents()
    failed = factory3.servers[0]
    assert failed.starts == 1
    assert "Impossibile avviare" in dialog3.status.text()
    assert not dialog3.copy_button.isEnabled()
    assert not dialog3.open_button.isEnabled()
    assert not dialog3.refresh_button.isEnabled()
    assert dialog3.restart_button.isVisible()
    assert dialog3.qr.isHidden()

    factory3.fail = False
    dialog3.restart_button.click()
    app.processEvents()
    assert len(factory3.servers) == 2
    recovered = factory3.servers[1]
    assert recovered.starts == 1
    assert dialog3.url_edit.text() == recovered.url()
    assert dialog3.copy_button.isEnabled()
    dialog3.close()
    app.processEvents()
    assert recovered.stops == 1

    print("transfer ui check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
