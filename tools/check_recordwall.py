"""Self-check for the native Record Wall: mock Navidrome, covers, playback.

Run from the repo root:
    .\\.venv\\Scripts\\python.exe tools\\check_recordwall.py
    .\\.venv\\Scripts\\python.exe tools\\check_recordwall.py --screenshots DIR

It starts a loopback mock of the Subsonic API, opens the real dialog, clicks a
spine, drags the arm to another track and asserts the player state. No real
Navidrome server or saved credentials are needed.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import struct
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

if "--screenshots" not in sys.argv:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_CHECK_DATA = Path(tempfile.gettempdir()) / "dynamic_island_recordwall_check"
_CHECK_DATA.mkdir(parents=True, exist_ok=True)
os.environ["APPDATA"] = str(_CHECK_DATA)
os.environ["XDG_CONFIG_HOME"] = str(_CHECK_DATA)
_SPOTIFY_KEYS = Path(tempfile.gettempdir()) / "dynamic_island_recordwall_spotify"
_SPOTIFY_KEYS.mkdir(parents=True, exist_ok=True)
os.environ["DYNAMIC_ISLAND_SPOTIFY_DIR"] = str(_SPOTIFY_KEYS)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import (QBuffer, QIODevice, QPointF, QRectF, Qt)
from PySide6.QtGui import (QColor, QFont, QImage, QLinearGradient, QPainter)
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from dynamic_island import theme
from dynamic_island.providers import navidrome
from dynamic_island.ui.recordwall import RecordWallDialog

USER = "test"
PASSWORD = "secret"
COLORS = ["#1b46d6", "#b8304f", "#17171a", "#d7c348", "#4c6f7e",
          "#8f3b2e", "#5c2542", "#71805f", "#e08a3c", "#274690",
          "#6b3f78", "#3f6f6a"]
ARTISTS = ["Ito & The Fold", "Nika Voss", "Atelier 9", "Lune Noire",
           "Selene", "Ida Park", "Fjord", "Coastline"]
TITLES = ["Slide Rule", "Afterimage", "Mercer", "Velvet Hours", "Blue Hour",
          "Paper Moon", "Northbound", "Tidal"]

ALBUMS = [
    {
        "id": f"al{i + 1}",
        "name": TITLES[i % 8] + (f" {i + 1}" if i > 7 else ""),
        "artist": ARTISTS[i % 8],
        "coverArt": f"al{i + 1}",
        "year": 1968 + (i % 31),
        "songCount": 3,
    }
    for i in range(24)
]
COVERS: dict[str, bytes] = {}


def _cover(index: int) -> bytes:
    size = 420
    album = ALBUMS[index]
    color = QColor(COLORS[index % len(COLORS)])
    image = QImage(size, size, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, color)
    gradient.setColorAt(1.0, color.darker(150))
    painter.fillRect(QRectF(0, 0, size, size), gradient)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(255, 255, 255, 46))
    painter.drawEllipse(QRectF(size * 0.55, size * 0.08, size * 0.5, size * 0.5))
    painter.setPen(QColor(255, 255, 255, 220))
    font = QFont()
    font.setPixelSize(16)
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.drawText(QRectF(28, 22, size - 56, 24),
                     Qt.AlignmentFlag.AlignLeft, album["artist"].upper())
    font.setPixelSize(52)
    font.setWeight(QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(QRectF(28, size * 0.58, size - 56, 110),
                     Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                     album["name"].split(" ")[0].upper())
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def _wav(seconds: int = 20, rate: int = 22050) -> bytes:
    samples = bytearray()
    for i in range(rate * seconds):
        samples += struct.pack("<h", int(math.sin(2 * math.pi * 220 * i / rate) * 900))
    header = b"RIFF" + struct.pack("<I", 36 + len(samples)) + b"WAVEfmt "
    header += struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    header += b"data" + struct.pack("<I", len(samples))
    return header + bytes(samples)


AUDIO = b""


def _songs(album: dict) -> list[dict]:
    return [{
        "id": f"{album['id']}-s{n}",
        "title": f"Track {n}",
        "artist": album["artist"],
        "album": album["name"],
        "albumId": album["id"],
        "track": n,
        "duration": 20,
    } for n in (1, 2, 3)]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        params = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        if not parsed.path.startswith("/rest/"):
            self.send_error(404)
            return
        method = parsed.path[6:].removesuffix(".view")
        expected = hashlib.md5((PASSWORD + params.get("s", "")).encode()).hexdigest()
        if params.get("u") != USER or params.get("t") != expected:
            self._json({"subsonic-response": {
                "status": "failed", "version": "1.16.1",
                "error": {"code": 40, "message": "Wrong username or password"}}})
            return
        base = {"status": "ok", "version": "1.16.1", "type": "navidrome"}
        if method == "ping":
            self._json({"subsonic-response": base})
        elif method == "getAlbumList2":
            size = min(int(params.get("size", "24")), 50)
            self._json({"subsonic-response": {
                **base, "albumList2": {"album": ALBUMS[:size]}}})
        elif method == "getAlbum":
            album = next((a for a in ALBUMS if a["id"] == params.get("id")),
                         ALBUMS[0])
            self._json({"subsonic-response": {
                **base, "album": {**album, "song": _songs(album)}}})
        elif method == "getCoverArt":
            data = COVERS.get(params.get("id"), b"")
            self._send(data, "image/png")
        elif method == "stream":
            self._send(AUDIO, "audio/wav")
        elif method == "scrobble":
            self._json({"subsonic-response": base})
        else:
            self._json({"subsonic-response": {
                **base, "status": "failed",
                "error": {"code": 70, "message": f"not implemented: {method}"}}})

    def _json(self, payload: dict) -> None:
        self._send(json.dumps(payload).encode(), "application/json")

    def _send(self, data: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _pump(app: QApplication, predicate, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


def _wait(app: QApplication, ms: int) -> None:
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def main() -> int:
    global AUDIO
    app = QApplication(sys.argv)
    COVERS.update({album["coverArt"]: _cover(index)
                   for index, album in enumerate(ALBUMS)})
    AUDIO = _wav()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    theme.apply("notte")
    credentials = navidrome.make_credentials(
        f"http://127.0.0.1:{port}", USER, PASSWORD)
    client = navidrome.NavidromeClient(credentials)
    client.ping()
    assert len(client.albums(24)) == 24, "album list is incomplete"
    tracks = client.album_tracks("al1")
    assert len(tracks) == 3, "album tracks are incomplete"
    assert client.cover_bytes("al1").startswith(b"\x89PNG"), "cover is not a PNG"

    dialog = RecordWallDialog()
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    dialog._start_wall(credentials)
    dialog.show()
    dialog._output.setVolume(0.0)
    dialog.grab()

    assert _pump(app, lambda: len(dialog._albums) == 24, 10), "wall did not load"
    assert _pump(app, lambda: len(dialog.view._covers) == 24, 10), "covers missing"

    view = dialog.view
    rect, index = view._album_hits[2]
    QTest.mouseClick(view, Qt.MouseButton.LeftButton,
                     pos=rect.center().toPoint())
    assert _pump(app, lambda: len(dialog._queue) == 3, 10), "spine click did not load"
    assert _pump(app, lambda: dialog._player.playbackState()
                 == QMediaPlayer.PlaybackState.PlayingState, 10), "playback did not start"
    assert _pump(app, lambda: dialog._player.position() > 400, 10), "no audio position"

    if "--screenshots" in sys.argv:
        folder = Path(sys.argv[sys.argv.index("--screenshots") + 1])
        folder.mkdir(parents=True, exist_ok=True)
        view.grab().save(str(folder / "recordwall-playing.png"))

    total = len(dialog._queue)
    platter = view._platter
    start = QPointF(platter.center().x(), platter.center().y()).toPoint()
    end = QPointF(platter.left() + platter.width() * 0.92,
                  platter.center().y()).toPoint()
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view, end, delay=30)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert _pump(app, lambda: dialog._index == total - 1, 10), "needle did not seek"
    assert _pump(app, lambda: dialog._player.playbackState()
                 == QMediaPlayer.PlaybackState.PlayingState, 10), "seek stopped audio"

    dialog._toggle()
    assert _pump(app, lambda: dialog._player.playbackState()
                 == QMediaPlayer.PlaybackState.PausedState, 5), "pause failed"
    dialog._toggle()
    assert _pump(app, lambda: dialog._player.playbackState()
                 == QMediaPlayer.PlaybackState.PlayingState, 5), "resume failed"

    dialog._next_track()
    _wait(app, 250)
    dialog._prev_track()
    _wait(app, 250)
    assert dialog._queue, "queue vanished"

    dialog.close()
    _wait(app, 200)
    server.shutdown()
    server.server_close()
    print("record wall check ok: 24 albums, covers, playback, needle, pause")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
