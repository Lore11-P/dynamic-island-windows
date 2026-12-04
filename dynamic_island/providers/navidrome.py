"""Navidrome / Subsonic client and background loader for the native record wall.

No third-party HTTP library: the client uses urllib, the provider runs fetches
on daemon threads and emits Qt signals. The password is only used once to build
the Subsonic token; only server, user, salt and token are written to disk.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import urlopen

from PySide6.QtCore import QObject, Signal

from .. import config

CREDENTIALS_PATH = config.DATA_DIR / "recordwall.json"
TIMEOUT = 12


class NavidromeError(Exception):
    """A user-facing Navidrome failure."""


@dataclass(frozen=True)
class Album:
    id: str
    title: str
    artist: str
    year: str
    cover_art: str


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    artist: str
    track: int
    duration: int


def normalize_server(value: str) -> str:
    server = (value or "").strip()
    if not server:
        return ""
    if not server.lower().startswith(("http://", "https://")):
        server = "https://" + server
    server = server.rstrip("/")
    if server.lower().endswith("/rest"):
        server = server[:-5].rstrip("/")
    parsed = urlparse(server)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise NavidromeError("Indirizzo del server non valido")
    return server


def make_credentials(server: str, user: str, password: str) -> dict:
    base = normalize_server(server)
    user = (user or "").strip()
    if not base or not user or not password:
        raise NavidromeError("Compila server, utente e password")
    salt = secrets.token_hex(8)
    token = hashlib.md5((password + salt).encode("utf-8")).hexdigest()
    return {"server": base, "user": user, "salt": salt, "token": token}


def _valid_credentials(data) -> dict | None:
    if not isinstance(data, dict):
        return None
    required = ("server", "user", "salt", "token")
    if not all(isinstance(data.get(key), str) and data[key] for key in required):
        return None
    return {key: data[key] for key in required}


def load_credentials() -> dict | None:
    try:
        data = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _valid_credentials(data)


def save_credentials(credentials: dict) -> None:
    data = _valid_credentials(credentials)
    if not data:
        raise NavidromeError("Credenziali non valide")
    config.ensure_data_dir()
    tmp = CREDENTIALS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, CREDENTIALS_PATH)


def clear_credentials() -> None:
    try:
        CREDENTIALS_PATH.unlink()
    except OSError:
        pass


class NavidromeClient:
    """Synchronous Subsonic API client. All ids are strings."""

    def __init__(self, credentials: dict):
        data = _valid_credentials(credentials)
        if not data:
            raise NavidromeError("Credenziali Navidrome incomplete")
        self.server = data["server"]
        self.user = data["user"]
        self._salt = data["salt"]
        self._token = data["token"]

    def _url(self, method: str, params: dict | None = None) -> str:
        query = {
            "u": self.user,
            "t": self._token,
            "s": self._salt,
            "v": "1.16.1",
            "c": "DynamicIsland",
            "f": "json",
        }
        if params:
            query.update({key: str(value) for key, value in params.items() if value is not None})
        return f"{self.server}/rest/{method}.view?{urlencode(query)}"

    def _request(self, method: str, params: dict | None = None) -> dict:
        try:
            with urlopen(self._url(method, params), timeout=TIMEOUT) as response:
                payload = json.loads(response.read().decode("utf-8", "replace"))
        except HTTPError as exc:
            raise NavidromeError(f"Server Navidrome: HTTP {exc.code}") from exc
        except (URLError, TimeoutError) as exc:
            raise NavidromeError("Navidrome non raggiungibile") from exc
        except ValueError as exc:
            raise NavidromeError("Risposta Navidrome non valida") from exc
        body = payload.get("subsonic-response") if isinstance(payload, dict) else None
        if not isinstance(body, dict):
            raise NavidromeError("Risposta non compatibile con Subsonic")
        if body.get("status") != "ok":
            error = body.get("error")
            message = error.get("message") if isinstance(error, dict) else ""
            raise NavidromeError(message or "Richiesta rifiutata da Navidrome")
        return body

    def ping(self) -> None:
        self._request("ping")

    def albums(self, limit: int = 24) -> list[Album]:
        body = self._request("getAlbumList2", {"type": "random", "size": limit})
        rows = (body.get("albumList2") or {}).get("album") or []
        if isinstance(rows, dict):
            rows = [rows]
        result = []
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            result.append(Album(
                id=str(row["id"]),
                title=str(row.get("name") or "Senza titolo"),
                artist=str(row.get("artist") or ""),
                year=str(row.get("year") or ""),
                cover_art=str(row.get("coverArt") or row["id"]),
            ))
        return result

    def album_tracks(self, album_id: str) -> list[Track]:
        body = self._request("getAlbum", {"id": album_id})
        album = body.get("album") or {}
        rows = album.get("song") or []
        if isinstance(rows, dict):
            rows = [rows]
        result = []
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, dict) or not row.get("id"):
                continue
            result.append(Track(
                id=str(row["id"]),
                title=str(row.get("title") or "Brano"),
                artist=str(row.get("artist") or ""),
                track=int(row.get("track") or index),
                duration=int(row.get("duration") or 0),
            ))
        return result

    def cover_url(self, cover_art: str, size: int = 700) -> str:
        return self._url("getCoverArt", {"id": cover_art, "size": size})

    def cover_bytes(self, cover_art: str) -> bytes:
        try:
            with urlopen(self.cover_url(cover_art), timeout=TIMEOUT) as response:
                return response.read()
        except (HTTPError, URLError, TimeoutError) as exc:
            raise NavidromeError("Copertina non disponibile") from exc

    def stream_url(self, song_id: str) -> str:
        return self._url("stream", {"id": song_id})

    def scrobble(self, song_id: str, submission: bool = False) -> None:
        try:
            urlopen(self._url("scrobble", {
                "id": song_id,
                "submission": "true" if submission else "false",
            }), timeout=5).close()
        except Exception:
            pass


class NavidromeProvider(QObject):
    """Fetches albums, tracks and covers off the GUI thread."""

    albums_ready = Signal(list)
    album_ready = Signal(str, list)
    cover_ready = Signal(str, bytes)
    ping_ok = Signal()
    ping_failed = Signal(str)
    error = Signal(str)

    def __init__(self, credentials: dict, parent: QObject | None = None):
        super().__init__(parent)
        self.client = NavidromeClient(credentials)
        self._stop = threading.Event()
        self._cover_cache: dict[str, bytes] = {}
        self._album_cache: dict[str, list[Track]] = {}
        self._inflight_covers: set[str] = set()
        self._lock = threading.Lock()

    def stop(self) -> None:
        self._stop.set()

    def _thread(self, target, *args) -> None:
        threading.Thread(target=target, args=args, daemon=True).start()

    def check(self) -> None:
        """Ping the server, emitting ping_ok or ping_failed (not error)."""
        def work():
            try:
                self.client.ping()
                if not self._stop.is_set():
                    self.ping_ok.emit()
            except Exception as exc:
                if not self._stop.is_set():
                    self.ping_failed.emit(str(exc))

        self._thread(work)

    def load_albums(self, limit: int = 24) -> None:
        def work():
            try:
                albums = self.client.albums(limit)
                if not self._stop.is_set():
                    self.albums_ready.emit(albums)
            except Exception as exc:
                if not self._stop.is_set():
                    self.error.emit(str(exc))

        self._thread(work)

    def load_album(self, album_id: str) -> None:
        with self._lock:
            cached = self._album_cache.get(album_id)
        if cached is not None:
            self.album_ready.emit(album_id, cached)
            return

        def work():
            try:
                tracks = self.client.album_tracks(album_id)
                with self._lock:
                    self._album_cache[album_id] = tracks
                if not self._stop.is_set():
                    self.album_ready.emit(album_id, tracks)
            except Exception as exc:
                if not self._stop.is_set():
                    self.error.emit(str(exc))

        self._thread(work)

    def load_cover(self, cover_art: str) -> None:
        with self._lock:
            cached = self._cover_cache.get(cover_art)
            if cached is not None:
                self.cover_ready.emit(cover_art, cached)
                return
            if cover_art in self._inflight_covers:
                return
            self._inflight_covers.add(cover_art)

        def work():
            try:
                data = self.client.cover_bytes(cover_art)
                with self._lock:
                    self._cover_cache[cover_art] = data
                    self._inflight_covers.discard(cover_art)
                if not self._stop.is_set():
                    self.cover_ready.emit(cover_art, data)
            except Exception:
                with self._lock:
                    self._inflight_covers.discard(cover_art)

        self._thread(work)

    def stream_url(self, song_id: str) -> str:
        return self.client.stream_url(song_id)

    def scrobble(self, song_id: str, submission: bool = False) -> None:
        self._thread(self.client.scrobble, song_id, submission)
