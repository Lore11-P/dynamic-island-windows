"""Self-check for clipboard history, exclusions, persistence and the dialog.

Offscreen only: temp data dirs, no network, no password-manager process.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QMimeData, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dynamic_island import config, i18n, platform  # noqa: E402
from dynamic_island.providers import clipboard as clip  # noqa: E402
from dynamic_island.ui.clipboard import ClipboardDialog  # noqa: E402

CFG = {"clipboard_max": 60, "clipboard_poll_ms": 100}


def _make(directory, maximum: int = 60) -> clip.ClipboardProvider:
    provider = clip.ClipboardProvider(
        {"clipboard_max": maximum, "clipboard_poll_ms": 100}, data_dir=directory)
    provider.is_excluded = lambda: False
    QGuiApplication.clipboard().clear()
    provider.start()
    return provider


def _add_text(provider, text: str) -> None:
    QGuiApplication.clipboard().setText(text)
    provider._capture()


def _texts(provider) -> list[str]:
    return [entry.get("text") for entry in provider.items()]


def check_text_capture_and_dedupe() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            _add_text(provider, "hello")
            items = provider.items()
            assert len(items) == 1, items
            assert items[0]["kind"] == "text"
            assert items[0]["text"] == "hello"
            assert items[0]["pinned"] is False
            assert items[0]["at"] > 0

            _add_text(provider, "hello")
            assert len(provider.items()) == 1, "same text not deduplicated"

            _add_text(provider, "world")
            assert _texts(provider) == ["world", "hello"], _texts(provider)

            QGuiApplication.clipboard().setText("   ")
            provider._capture()
            assert len(provider.items()) == 2, "blank text captured"

            QGuiApplication.clipboard().setText("x" * 10001)
            provider._capture()
            assert len(provider.items()) == 2, "too-long text captured"
        finally:
            provider.stop()
    print("text capture/dedupe ok")


def check_eviction_keeps_pinned() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp, maximum=3)
        try:
            for text in ("a", "b", "c"):
                _add_text(provider, text)
            pinned = next(e for e in provider.items() if e["text"] == "b")
            assert provider.toggle_pin(pinned["id"])
            _add_text(provider, "d")
            _add_text(provider, "e")
            items = provider.items()
            assert len(items) == 3, items
            assert _texts(provider) == ["e", "d", "b"], _texts(provider)
            assert items[-1]["pinned"] is True
            assert provider.toggle_pin(pinned["id"])
            assert provider.items()[-1]["pinned"] is False
        finally:
            provider.stop()
    print("eviction keeps pinned ok")


def check_search_and_pin() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            _add_text(provider, "Hello World")
            _add_text(provider, "meeting notes")
            assert len(provider.search("HELLO")) == 1
            assert len(provider.search("notes")) == 1
            assert provider.search("missing") == []
            assert len(provider.search("")) == 2

            entry = provider.items()[0]
            assert provider.toggle_pin(entry["id"])
            assert provider.items()[0]["pinned"] is True
            assert provider.toggle_pin(entry["id"])
            assert provider.items()[0]["pinned"] is False
        finally:
            provider.stop()
    print("search/pin ok")


def check_copy_suppresses_recapture() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            _add_text(provider, "one")
            _add_text(provider, "two")
            target = next(e for e in provider.items() if e["text"] == "one")
            assert provider.copy(target["id"])
            assert QGuiApplication.clipboard().text() == "one"
            provider._capture()
            assert _texts(provider) == ["two", "one"], "copy recaptured"
            assert not provider.copy("missing")
        finally:
            provider.stop()
    print("copy suppression ok")


def check_remove_deletes_image() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            provider._images.mkdir(parents=True, exist_ok=True)
            path = provider._images / "manual.png"
            image = QImage(16, 16, QImage.Format.Format_RGB32)
            image.fill(QColor("red"))
            assert image.save(str(path), "PNG")
            provider._items.insert(0, {
                "id": "img1", "kind": "image", "text": "", "path": str(path),
                "files": [], "pinned": False, "at": time.time(),
            })
            assert provider.remove("img1")
            assert not path.exists(), "image file not deleted"
            assert not provider.remove("img1")

            outside = Path(tmp) / "keep.txt"
            outside.write_text("keep", encoding="utf-8")
            provider._items.insert(0, {
                "id": "img2", "kind": "image", "text": "", "path": str(outside),
                "files": [], "pinned": False, "at": time.time(),
            })
            assert provider.remove("img2")
            assert outside.exists(), "deleted a file outside the clipboard folder"
        finally:
            provider.stop()
    print("remove image ok")


def check_files_and_clear() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            one = Path(tmp) / "report.txt"
            two = Path(tmp) / "notes.md"
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(one)), QUrl.fromLocalFile(str(two))])
            QGuiApplication.clipboard().setMimeData(mime)
            provider._capture()
            items = provider.items()
            assert len(items) == 1 and items[0]["kind"] == "files", items
            assert items[0]["files"] == [str(one), str(two)]
            assert provider.copy(items[0]["id"])
            urls = QGuiApplication.clipboard().mimeData().urls()
            assert [os.path.normpath(u.toLocalFile()) for u in urls] == \
                [str(one), str(two)]

            _add_text(provider, "keep")
            keep = provider.items()[0]
            provider.toggle_pin(keep["id"])
            _add_text(provider, "drop")
            provider.clear(keep_pinned=True)
            assert _texts(provider) == ["keep"], _texts(provider)
            provider.clear()
            assert provider.items() == []
        finally:
            provider.stop()
    print("files/clear ok")


def check_dialog_clear_keeps_pinned() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            _add_text(provider, "pin me")
            provider.toggle_pin(provider.items()[0]["id"])
            _add_text(provider, "drop me")
            hub = _FakeHub(provider)
            dialog = ClipboardDialog(hub)
            try:
                assert dialog.clear_button.text() == "Svuota non fissati"
                dialog._clear()
            finally:
                dialog.close()
            assert _texts(provider) == ["pin me"], _texts(provider)
        finally:
            provider.stop()
    print("dialog clear keeps pinned ok")


def check_repeat_after_clear_and_remove() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            _add_text(provider, "again")
            provider.clear()
            _add_text(provider, "again")
            assert _texts(provider) == ["again"], \
                "same content ignored after clearing history"

            provider.remove(provider.items()[0]["id"])
            _add_text(provider, "again")
            assert _texts(provider) == ["again"], \
                "same content ignored after deleting the entry"
        finally:
            provider.stop()
    print("repeat after clear/remove ok")


def check_privacy_storage() -> None:
    assert config.DEFAULT_CONFIG["show_clipboard"] is False, \
        "clipboard history must be opt-in"
    if platform.IS_WINDOWS:
        local = str(platform.local_data_dir()).lower()
        roaming = str(platform.config_dir()).lower()
        assert "local" in local, local
        assert local != roaming, (local, roaming)
    print("privacy storage ok")


def check_persistence_and_corrupt_json() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            _add_text(provider, "persist me")
            entry = provider.items()[0]
            provider.toggle_pin(entry["id"])
            provider.stop()

            reloaded = clip.ClipboardProvider(CFG, data_dir=tmp)
            items = reloaded.items()
            assert len(items) == 1 and items[0]["text"] == "persist me"
            assert items[0]["pinned"] is True
        finally:
            provider.stop()

        (Path(tmp) / "clipboard.json").write_text("{not json", encoding="utf-8")
        broken = clip.ClipboardProvider(CFG, data_dir=tmp)
        assert broken.items() == [], "corrupt JSON not tolerated"

        (Path(tmp) / "clipboard.json").write_text(
            '[{"id": "1", "kind": "image", "path": "missing.png"},'
            ' {"id": "2", "kind": "text", "text": "dup", "at": "bad"},'
            ' {"id": "3", "kind": "text", "text": "dup"}]',
            encoding="utf-8")
        cleaned = clip.ClipboardProvider(CFG, data_dir=tmp)
        assert len(cleaned.items()) == 1, cleaned.items()
        assert cleaned.items()[0]["text"] == "dup"
        assert cleaned.items()[0]["at"] == 0.0

    with tempfile.TemporaryDirectory() as tmp:
        images = Path(tmp) / "clipboard"
        images.mkdir(parents=True, exist_ok=True)
        used = images / "used.png"
        orphan = images / "orphan.png"
        image = QImage(20, 20, QImage.Format.Format_RGB32)
        image.fill(QColor("green"))
        assert image.save(str(used), "PNG")
        assert image.save(str(orphan), "PNG")
        digest = hashlib.sha1(used.read_bytes()).hexdigest()
        (Path(tmp) / "clipboard.json").write_text(
            f'[{{"id": "img", "kind": "image", "path": "{used.as_posix()}",'
            f' "at": 1}}]', encoding="utf-8")
        provider = clip.ClipboardProvider(CFG, data_dir=tmp)
        items = provider.items()
        assert len(items) == 1 and items[0]["sha1"] == digest, items
        assert not orphan.exists(), "orphan image survived load"
    print("persistence/corrupt ok")


class _FakeUser32:
    def __init__(self, marker: str, handle: int = 0):
        self.marker = marker
        self.handle = handle

    def OpenClipboard(self, hwnd):
        return True

    def RegisterClipboardFormatW(self, name):
        return 700 if name == self.marker else 0

    def IsClipboardFormatAvailable(self, fmt):
        return fmt == 700

    def GetClipboardData(self, fmt):
        return self.handle

    def CloseClipboard(self):
        return True


class _FakeKernel32:
    def __init__(self, value: int):
        self.value = ctypes.c_uint32(value)

    def GlobalLock(self, handle):
        return ctypes.addressof(self.value)

    def GlobalUnlock(self, handle):
        return True


class _BusyUser32:
    def OpenClipboard(self, hwnd):
        return False


def check_exclusions() -> None:
    assert clip.is_password_manager("KeePassXC.exe")
    assert clip.is_password_manager("1Password.exe")
    assert clip.is_password_manager("Bitwarden.exe")
    assert not clip.is_password_manager("notepad.exe")

    if platform.IS_WINDOWS:
        for marker in ("ExcludeClipboardContentFromMonitorProcessing",
                       "Clipboard Viewer Ignore"):
            assert clip.format_excluded(_FakeUser32(marker)), marker
        assert not clip.format_excluded(_FakeUser32("OtherFormat"))
        assert clip.format_excluded(_BusyUser32()) is None
        history = "CanIncludeInClipboardHistory"
        assert clip.format_excluded(_FakeUser32(history, handle=42), _FakeKernel32(0))
        assert not clip.format_excluded(_FakeUser32(history, handle=42), _FakeKernel32(1))
    else:
        print("windows clipboard formats skipped (not Windows)")

    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            provider.is_excluded = lambda: True
            QGuiApplication.clipboard().setText("secret")
            provider._capture()
            assert provider.items() == [], "excluded content captured"
            provider.is_excluded = lambda: False  # focus moved away
            provider._capture()
            assert provider.items() == [], \
                "excluded content stored after the focus moved away"
            QGuiApplication.clipboard().setText("public")
            provider._capture()
            assert _texts(provider) == ["public"], _texts(provider)
        finally:
            provider.stop()
    print("exclusions ok")


class _FakeHub:
    def __init__(self, provider):
        self.clipboard_provider = provider
        self.clipboard = provider.items() if provider else []

    def copy_clipboard(self, entry_id):
        return self.clipboard_provider.copy(entry_id)

    def toggle_clipboard_pin(self, entry_id):
        self.clipboard_provider.toggle_pin(entry_id)

    def remove_clipboard(self, entry_id):
        self.clipboard_provider.remove(entry_id)

    def clear_clipboard(self, keep_pinned=False):
        self.clipboard_provider.clear(keep_pinned)


def check_dialog() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        provider = _make(tmp)
        try:
            _add_text(provider, "dialog item")
            provider._images.mkdir(parents=True, exist_ok=True)
            thumb_path = provider._images / "dialog.png"
            image = QImage(80, 40, QImage.Format.Format_RGB32)
            image.fill(QColor("blue"))
            assert image.save(str(thumb_path), "PNG")
            provider._items.insert(0, {
                "id": "dialog-image", "kind": "image", "text": "",
                "path": str(thumb_path), "files": [], "pinned": False,
                "at": time.time(),
            })
            dialog = ClipboardDialog(_FakeHub(provider))
            try:
                assert dialog.list.count() == 2
                assert dialog.copy_button.isEnabled()
                assert not dialog.list.item(0).icon().isNull()
                dialog.search.setText("none-match")
                assert dialog.list.count() == 1
                assert not dialog.copy_button.isEnabled()
            finally:
                dialog.close()

            empty = ClipboardDialog(_FakeHub(None))
            try:
                assert empty.list.count() == 1
                assert "non disponibili" in empty.list.item(0).text()
                assert not empty.clear_button.isEnabled()
            finally:
                empty.close()
        finally:
            provider.stop()
    print("dialog ok")


def check_translations() -> None:
    i18n.set_language("en")
    try:
        for key in ("Appunti", "Appunti\u2026", "Cerca negli appunti", "Copia",
                    "Fissa", "Non fissare", "Elimina", "Svuota",
                    "Svuota non fissati", "Nessun appunto",
                    "Appunti non disponibili", "Nessun risultato", "ieri",
                    "Immagine", "ora",
                    "La cronologia resta su questo PC e non è cifrata; i gestori "
                    "di password sono esclusi."):
            assert i18n.t(key) != key, f"missing EN for {key!r}"
    finally:
        i18n.set_language("it")
    print("translations ok")


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841
    check_translations()
    check_text_capture_and_dedupe()
    check_eviction_keeps_pinned()
    check_search_and_pin()
    check_copy_suppresses_recapture()
    check_files_and_clear()
    check_dialog_clear_keeps_pinned()
    check_repeat_after_clear_and_remove()
    check_privacy_storage()
    check_remove_deletes_image()
    check_persistence_and_corrupt_json()
    check_exclusions()
    check_dialog()
    print("clipboard check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
