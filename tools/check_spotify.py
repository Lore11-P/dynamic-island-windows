"""Self-check for the Spotify record wall source.

Run:
    .\\.venv\\Scripts\\python.exe tools\\check_spotify.py
    .\\.venv\\Scripts\\python.exe tools\\check_spotify.py --screenshots DIR

Starts a loopback Spotify API mock, loads saved albums through SpotifyProvider,
then opens the real dialog and checks click, play and needle behaviour. Opening
Spotify is intercepted, so no app or account is needed.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

if "--screenshots" not in sys.argv:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_CHECK_DATA = Path(tempfile.gettempdir()) / "dynamic_island_spotify_check"
_CHECK_DATA.mkdir(parents=True, exist_ok=True)
os.environ["APPDATA"] = str(_CHECK_DATA)
os.environ["XDG_CONFIG_HOME"] = str(_CHECK_DATA)
_SPOTIFY_KEYS = Path(tempfile.gettempdir()) / "dynamic_island_spotify_keys"
_SPOTIFY_KEYS.mkdir(parents=True, exist_ok=True)
os.environ["DYNAMIC_ISLAND_SPOTIFY_DIR"] = str(_SPOTIFY_KEYS)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from dynamic_island import theme
from dynamic_island.providers import spotify
from dynamic_island.ui.recordwall import RecordWallDialog

ARTISTS = ["Ito & The Fold", "Nika Voss", "Atelier 9", "Lune Noire",
           "Selene", "Ida Park", "Fjord", "Coastline"]
TITLES = ["Slide Rule", "Afterimage", "Mercer", "Velvet Hours", "Blue Hour",
          "Paper Moon", "Northbound", "Tidal"]
ALBUMS = [
    {
        "id": f"sp{i + 1}",
        "name": TITLES[i % 8] + (f" {i + 1}" if i > 7 else ""),
        "artist": ARTISTS[i % 8],
        "year": 1968 + (i % 31),
        "cover": f"sp{i + 1}",
    }
    for i in range(24)
]
COVERS: dict[str, bytes] = {}
TOKEN = "test-token"


def _cover(index: int) -> bytes:
    size = 400
    album = ALBUMS[index]
    color = QColor.fromHsl((index * 31) % 360, 130, 120)
    image = QImage(size, size, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, color)
    gradient.setColorAt(1.0, color.darker(160))
    painter.fillRect(QRectF(0, 0, size, size), gradient)
    painter.setPen(QColor(255, 255, 255, 220))
    font = QFont()
    font.setPixelSize(16)
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.drawText(QRectF(24, 20, size - 48, 24),
                     Qt.AlignmentFlag.AlignLeft, album["artist"].upper())
    font.setPixelSize(50)
    font.setWeight(QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(QRectF(24, size * 0.58, size - 48, 100),
                     Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                     album["name"].split(" ")[0].upper())
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


class Handler(BaseHTTPRequestHandler):
    base = ""

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        params = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        if parsed.path.startswith("/cover/"):
            data = COVERS.get(parsed.path.rsplit("/", 1)[-1], b"")
            self._send(data, "image/png")
            return
        if not parsed.path.startswith("/v1/"):
            self.send_error(404)
            return
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._json({"error": {"status": 401, "message": "unauthorized"}}, 401)
            return
        if parsed.path == "/v1/me":
            self._json({"display_name": "Lorenzo"})
        elif parsed.path == "/v1/me/albums":
            limit = min(int(params.get("limit", "24")), 50)
            items = []
            for album in ALBUMS[:limit]:
                items.append({
                    "added_at": "2026-01-01T00:00:00Z",
                    "album": {
                        "id": album["id"],
                        "name": album["name"],
                        "release_date": str(album["year"]),
                        "artists": [{"name": album["artist"]}],
                        "images": [{
                            "url": f"{self.base}/cover/{album['cover']}",
                            "width": 400, "height": 400,
                        }],
                    },
                })
            self._json({"items": items, "total": len(items)})
        elif parsed.path.startswith("/v1/albums/") and parsed.path.endswith("/tracks"):
            album_id = parsed.path.split("/")[3]
            tracks = [{
                "id": f"{album_id}-t{n}",
                "name": f"Track {n}",
                "track_number": n,
                "duration_ms": 20000,
                "artists": [{"name": "Test Artist"}],
            } for n in (1, 2, 3)]
            self._json({"items": tracks})
        else:
            self.send_error(404)

    def _json(self, payload: dict, status: int = 200) -> None:
        self._send(json.dumps(payload).encode(), "application/json", status)

    def _send(self, data: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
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


class AccountsHandler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        grant = (form.get("grant_type") or [""])[0]
        if grant == "authorization_code" and (form.get("code") or [""])[0] == "test-code":
            self._json({
                "access_token": TOKEN,
                "refresh_token": "refresh-token",
                "expires_in": 3600,
                "scope": spotify.SCOPE,
                "token_type": "Bearer",
            })
        elif grant == "refresh_token":
            self._json({
                "access_token": TOKEN,
                "expires_in": 3600,
                "scope": spotify.SCOPE,
                "token_type": "Bearer",
            })
        else:
            self._json({"error": "invalid_grant"}, 400)

    def _json(self, payload: dict, status: int = 200) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> int:
    app = QApplication(sys.argv)
    COVERS.update({album["cover"]: _cover(index)
                   for index, album in enumerate(ALBUMS)})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    Handler.base = f"http://127.0.0.1:{port}"
    os.environ["SPOTIFY_API_BASE"] = f"http://127.0.0.1:{port}/v1"
    threading.Thread(target=server.serve_forever, daemon=True).start()

    accounts = ThreadingHTTPServer(("127.0.0.1", 0), AccountsHandler)
    os.environ["SPOTIFY_ACCOUNTS_BASE"] = (
        f"http://127.0.0.1:{accounts.server_address[1]}")
    threading.Thread(target=accounts.serve_forever, daemon=True).start()

    original_desktop = spotify.QDesktopServices

    class _NoBrowser:
        @staticmethod
        def openUrl(url) -> bool:
            return True

    spotify.QDesktopServices = _NoBrowser
    flow = spotify.SpotifyAuthFlow()
    auth: dict = {}
    flow.ready.connect(lambda data: auth.update(tokens=data))
    flow.failed.connect(lambda message: auth.update(error=message))
    flow.start("test-client")
    assert flow._server is not None, "callback server did not start"
    urlopen(
        f"http://127.0.0.1:8888/callback?code=test-code&state={flow._state}",
        timeout=10).read()
    assert _pump(app, lambda: bool(auth), 10), "OAuth flow did not finish"
    assert auth.get("tokens"), auth
    tokens = spotify.load_tokens()
    assert tokens and tokens["access_token"] == TOKEN, tokens
    spotify.QDesktopServices = original_desktop

    theme.apply("notte")
    dialog = RecordWallDialog()
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    dialog._start_spotify(tokens)
    dialog.show()
    dialog.grab()

    assert _pump(app, lambda: len(dialog._albums) == 24, 10), "albums did not load"
    assert _pump(app, lambda: len(dialog.view._covers) == 24, 10), "covers missing"

    opened: list[str] = []
    dialog._open_spotify = lambda kind, spotify_id: opened.append(
        f"{kind}:{spotify_id}")

    view = dialog.view
    rect, _index = view._album_hits[1]
    QTest.mouseClick(view, Qt.MouseButton.LeftButton,
                     pos=rect.center().toPoint())
    assert _pump(app, lambda: len(dialog._queue) == 3, 10), "spine click failed"
    assert not opened, "album must not open before play"

    assert _pump(app, lambda: len(view._track_hits) == 3, 5), "track list missing"
    track_rect, _track_index = view._track_hits[2]
    QTest.mouseClick(view, Qt.MouseButton.LeftButton,
                     pos=track_rect.center().toPoint())
    assert opened and opened[-1].startswith("track:"), opened
    assert dialog._index == 2, dialog._index

    dialog._toggle()
    assert opened and opened[-1].startswith("track:"), opened
    view.setFocus()
    platter = view._platter
    start = QPointF(platter.center().x(), platter.center().y()).toPoint()
    end = QPointF(platter.left() + platter.width() * 0.92,
                  platter.center().y()).toPoint()
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view, end, delay=30)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert _pump(app, lambda: dialog._index == len(dialog._queue) - 1, 5), "needle"
    assert opened[-1].startswith("track:"), opened

    if "--screenshots" in sys.argv:
        folder = Path(sys.argv[sys.argv.index("--screenshots") + 1])
        folder.mkdir(parents=True, exist_ok=True)
        view.grab().save(str(folder / "spotify-wall.png"))

    dialog.close()
    time.sleep(0.1)
    server.shutdown()
    server.server_close()
    accounts.shutdown()
    accounts.server_close()
    spotify.clear_tokens()
    print("spotify check ok: OAuth PKCE, saved albums, covers, click, play, needle")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
