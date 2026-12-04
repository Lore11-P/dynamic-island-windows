"""Spotify Web API client for the record wall.

Only the user's saved albums are read (scope ``user-library-read``). Spotify
does not expose audio streams: the wall shows the library and opens albums or
tracks in the Spotify app through their ``spotify:`` URI.

OAuth uses Authorization Code with PKCE: no client secret is stored. The
callback is received on loopback, so the redirect URI registered in the
Spotify app must be exactly ``http://127.0.0.1:8888/callback``.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import re
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlparse
from urllib.request import Request, urlopen

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from .. import config

API_BASE = "https://api.spotify.com/v1"
ACCOUNTS_BASE = "https://accounts.spotify.com"
REDIRECT_URI = "http://127.0.0.1:8888/callback"
CALLBACK_PORT = 8888
SCOPE = "user-library-read"

# Spotify API data lives outside the app data directory: Desktop\API keys\spotify.
# `api.txt` holds the public Client ID; `tokens.dat` holds the OAuth tokens
# encrypted with Windows DPAPI. Override the directory only for tests.
KEY_DIR = Path(os.environ.get("DYNAMIC_ISLAND_SPOTIFY_DIR")
               or (Path.home() / "Desktop" / "API keys" / "spotify"))
API_PATH = KEY_DIR / "api.txt"
TOKENS_PATH = KEY_DIR / ("tokens.dat" if os.name == "nt" else "tokens.json")
LEGACY_TOKENS = config.DATA_DIR / "spotify.json"
LEGACY_CLIENT = config.DATA_DIR / "spotify-client.json"
TIMEOUT = 15
AUTH_TIMEOUT = 180
_DPAPI_UI_FORBIDDEN = 0x1
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_SECURED = False


class SpotifyError(Exception):
    """A user-facing Spotify failure."""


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


def _api_base() -> str:
    return (os.environ.get("SPOTIFY_API_BASE") or API_BASE).rstrip("/")


def _accounts_base() -> str:
    return (os.environ.get("SPOTIFY_ACCOUNTS_BASE") or ACCOUNTS_BASE).rstrip("/")


def make_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def authorize_url(client_id: str, verifier: str, state: str) -> str:
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    query = urlencode({
        "response_type": "code",
        "client_id": client_id,
        "scope": SCOPE,
        "redirect_uri": REDIRECT_URI,
        "state": state,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
    })
    return f"{_accounts_base()}/authorize?{query}"


def _token_request(data: dict) -> dict:
    body = urlencode(data).encode("ascii")
    request = Request(
        _accounts_base() + "/api/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urlopen(request, timeout=TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace"))
            reason = payload.get("error_description") or payload.get("error")
        except Exception:
            reason = f"HTTP {exc.code}"
        raise SpotifyError(reason or "Spotify ha rifiutato il token") from exc
    except (URLError, TimeoutError) as exc:
        raise SpotifyError("Spotify non raggiungibile") from exc
    except ValueError as exc:
        raise SpotifyError("Risposta Spotify non valida") from exc
    if not isinstance(payload, dict) or not payload.get("access_token"):
        raise SpotifyError("Spotify non ha restituito un token")
    return payload


def exchange_code(client_id: str, code: str, verifier: str) -> dict:
    payload = _token_request({
        "client_id": client_id,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "code_verifier": verifier,
    })
    return _tokens_from_payload(client_id, payload)


def refresh_tokens(client_id: str, refresh_token: str) -> dict:
    payload = _token_request({
        "client_id": client_id,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    })
    if not payload.get("refresh_token"):
        payload["refresh_token"] = refresh_token
    return _tokens_from_payload(client_id, payload)


def _tokens_from_payload(client_id: str, payload: dict) -> dict:
    return {
        "client_id": client_id,
        "access_token": str(payload.get("access_token") or ""),
        "refresh_token": str(payload.get("refresh_token") or ""),
        "expires_at": time.time() + max(30, int(payload.get("expires_in") or 3600)) - 60,
        "scope": str(payload.get("scope") or SCOPE),
        "display_name": "",
    }


def _valid_tokens(data) -> dict | None:
    if not isinstance(data, dict):
        return None
    if not data.get("client_id") or not data.get("access_token"):
        return None
    if not data.get("refresh_token"):
        return None
    result = dict(data)
    result["expires_at"] = float(result.get("expires_at") or 0)
    result["scope"] = str(result.get("scope") or SCOPE)
    result["display_name"] = str(result.get("display_name") or "")
    return result


def _grant_file(path: Path) -> None:
    if os.name != "nt" or not path.exists():
        return
    user = (os.environ.get("USERNAME") or os.environ.get("USER") or "").strip()
    if not user:
        return
    command = ["icacls", str(path), "/grant:r", f"{user}:F",
               "/grant:r", "SYSTEM:F"]
    try:
        subprocess.run(command, capture_output=True, timeout=10,
                       creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        pass


def _secure_dir() -> None:
    """Create the folder and restrict it to the current user."""
    global _SECURED
    existed = KEY_DIR.exists()
    try:
        KEY_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SpotifyError(
            f"Impossibile creare {KEY_DIR}") from exc
    if _SECURED and existed:
        return
    if os.name == "nt":
        user = (os.environ.get("USERNAME") or os.environ.get("USER") or "").strip()
        if user:
            try:
                command = ["icacls", str(KEY_DIR), "/inheritance:r",
                           "/grant:r", f"{user}:(OI)(CI)F",
                           "/grant:r", "SYSTEM:(OI)(CI)F"]
                subprocess.run(command, capture_output=True, timeout=10,
                               creationflags=_NO_WINDOW)
            except (OSError, subprocess.SubprocessError):
                pass
            for path in (API_PATH, TOKENS_PATH):
                _grant_file(path)
    else:
        try:
            os.chmod(KEY_DIR, 0o700)
        except OSError:
            pass
    _SECURED = True


def _api_text(client_id: str) -> str:
    return (
        "# Spotify API - Dynamic Island Record Wall\n"
        "# Incolla qui il Client ID dell'app Spotify (NON il Client Secret).\n"
        "# I token OAuth sono separati, cifrati con DPAPI, in tokens.dat.\n"
        f"client_id={client_id}\n")


def _read_api() -> str:
    try:
        text = API_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""
    match = re.search(r"(?im)^\s*client_id\s*=\s*([^\s#]+)\s*$", text)
    return match.group(1).strip() if match else ""


def _write_api(client_id: str) -> None:
    _secure_dir()
    tmp = API_PATH.with_suffix(".tmp")
    tmp.write_text(_api_text(client_id.strip()), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, API_PATH)
    _grant_file(API_PATH)


def _legacy_client_id() -> str:
    for path in (LEGACY_CLIENT, LEGACY_TOKENS):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            client_id = str(data.get("client_id") or "").strip()
            if client_id:
                return client_id
    return ""


def _ensure_dir() -> None:
    _secure_dir()
    if not API_PATH.exists():
        _write_api(_legacy_client_id())


def _migrate_client() -> None:
    current = _read_api()
    if not current:
        legacy = _legacy_client_id()
        if legacy:
            _write_api(legacy)
            current = legacy
    if current:
        try:
            LEGACY_CLIENT.unlink()
        except OSError:
            pass


def _dpapi(data: bytes, protect: bool) -> bytes:
    if os.name != "nt":
        return data

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32),
                    ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    buffer = ctypes.create_string_buffer(data)
    blob_in = _Blob(len(data), ctypes.cast(
        buffer, ctypes.POINTER(ctypes.c_ubyte)))
    blob_out = _Blob()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    function.argtypes = [
        ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
        ctypes.POINTER(_Blob)]
    function.restype = ctypes.c_int
    if not function(ctypes.byref(blob_in), None, None, None, None,
                    _DPAPI_UI_FORBIDDEN, ctypes.byref(blob_out)):
        raise SpotifyError(
            "DPAPI non disponibile: " + ctypes.FormatError(
                ctypes.get_last_error()))
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        kernel32.LocalFree(blob_out.pbData)


def _read_tokens_raw() -> dict:
    raw = TOKENS_PATH.read_bytes()
    if os.name == "nt":
        raw = _dpapi(raw, protect=False)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("token store is not an object")
    return data


def _write_tokens_raw(data: dict) -> None:
    _secure_dir()
    raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
    if os.name == "nt":
        raw = _dpapi(raw, protect=True)
    tmp = TOKENS_PATH.with_suffix(".tmp")
    tmp.write_bytes(raw)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, TOKENS_PATH)
    _grant_file(TOKENS_PATH)


def _migrate_tokens() -> None:
    if TOKENS_PATH.exists():
        try:
            LEGACY_TOKENS.unlink()
        except OSError:
            pass
        return
    try:
        data = json.loads(LEGACY_TOKENS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    valid = _valid_tokens(data)
    if valid is None:
        return
    try:
        _write_tokens_raw(valid)
    except (OSError, SpotifyError):
        return
    try:
        LEGACY_TOKENS.unlink()
    except OSError:
        pass


def load_tokens() -> dict | None:
    _ensure_dir()
    _migrate_tokens()
    try:
        data = _read_tokens_raw()
    except (OSError, ValueError, SpotifyError):
        return None
    result = _valid_tokens(data)
    if result is None:
        return None
    client_id = load_client_id()
    if client_id:
        if result.get("client_id") and client_id != result["client_id"]:
            return None
        result["client_id"] = client_id
    return result


def save_tokens(tokens: dict) -> None:
    data = _valid_tokens(tokens)
    if data is None:
        raise SpotifyError("Token Spotify non validi")
    _ensure_dir()
    if not _read_api():
        _write_api(data["client_id"])
    _write_tokens_raw(data)


def clear_tokens() -> None:
    try:
        TOKENS_PATH.unlink()
    except OSError:
        pass


def load_client_id() -> str:
    _ensure_dir()
    _migrate_client()
    return _read_api()


def save_client_id(client_id: str) -> None:
    client_id = (client_id or "").strip()
    if not client_id:
        return
    _ensure_dir()
    _write_api(client_id)


class SpotifyClient:
    """Synchronous Spotify client. Token refresh is automatic."""

    def __init__(self, tokens: dict):
        data = _valid_tokens(tokens)
        if data is None:
            raise SpotifyError("Token Spotify incompleti")
        self.tokens = data
        self._lock = threading.Lock()

    def _ensure_token(self, force: bool = False) -> str:
        with self._lock:
            if force or self.tokens["expires_at"] <= time.time() + 30:
                fresh = refresh_tokens(
                    self.tokens["client_id"], self.tokens["refresh_token"])
                fresh["display_name"] = self.tokens.get("display_name", "")
                self.tokens = fresh
                try:
                    save_tokens(fresh)
                except SpotifyError:
                    pass
            return self.tokens["access_token"]

    def _get(self, path: str, params: dict | None = None,
             retry: bool = True) -> dict:
        query = urlencode({k: v for k, v in (params or {}).items()
                           if v is not None})
        url = _api_base() + path + (f"?{query}" if query else "")
        request = Request(url, headers={
            "Authorization": f"Bearer {self._ensure_token()}",
            "Accept": "application/json",
        })
        try:
            with urlopen(request, timeout=TIMEOUT) as response:
                payload = json.loads(response.read().decode("utf-8", "replace"))
        except HTTPError as exc:
            if exc.code == 401 and retry:
                self._ensure_token(force=True)
                return self._get(path, params, retry=False)
            if exc.code == 429:
                raise SpotifyError(
                    "Spotify ha limitato le richieste: riprova tra poco") from exc
            if exc.code == 403:
                raise SpotifyError(
                    "Spotify ha negato l'accesso: serve un account Premium") from exc
            raise SpotifyError(f"Spotify: HTTP {exc.code}") from exc
        except (URLError, TimeoutError) as exc:
            raise SpotifyError("Spotify non raggiungibile") from exc
        except ValueError as exc:
            raise SpotifyError("Risposta Spotify non valida") from exc
        if not isinstance(payload, dict):
            raise SpotifyError("Risposta Spotify non valida")
        return payload

    def me(self) -> dict:
        return self._get("/me")

    def saved_albums(self, limit: int = 24) -> list[Album]:
        body = self._get("/me/albums", {"limit": max(1, min(50, limit))})
        rows = body.get("items") or []
        result = []
        for row in rows:
            album = row.get("album") if isinstance(row, dict) else None
            if not isinstance(album, dict) or not album.get("id"):
                continue
            images = album.get("images") or []
            image = max(
                (item for item in images if isinstance(item, dict)
                 and item.get("url")),
                key=lambda item: int(item.get("width") or 0),
                default={})
            artists = album.get("artists") or []
            artist = ", ".join(
                str(item.get("name")) for item in artists
                if isinstance(item, dict) and item.get("name"))
            result.append(Album(
                id=str(album["id"]),
                title=str(album.get("name") or "Senza titolo"),
                artist=artist,
                year=str(album.get("release_date") or "")[:4],
                cover_art=str(image.get("url") or album["id"]),
            ))
        return result

    def album_tracks(self, album_id: str) -> list[Track]:
        body = self._get(f"/albums/{quote(album_id)}/tracks", {"limit": 50})
        rows = body.get("items") or []
        result = []
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, dict) or not row.get("id"):
                continue
            artists = row.get("artists") or []
            artist = ", ".join(
                str(item.get("name")) for item in artists
                if isinstance(item, dict) and item.get("name"))
            result.append(Track(
                id=str(row["id"]),
                title=str(row.get("name") or "Brano"),
                artist=artist,
                track=int(row.get("track_number") or index),
                duration=int(round(int(row.get("duration_ms") or 0) / 1000)),
            ))
        return result

    @staticmethod
    def cover_bytes(url: str) -> bytes:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise SpotifyError("Copertina Spotify non valida")
        try:
            with urlopen(url, timeout=TIMEOUT) as response:
                return response.read()
        except (HTTPError, URLError, TimeoutError) as exc:
            raise SpotifyError("Copertina Spotify non disponibile") from exc


class SpotifyProvider(QObject):
    """Fetches saved albums, tracks and covers off the GUI thread."""

    albums_ready = Signal(list)
    album_ready = Signal(str, list)
    cover_ready = Signal(str, bytes)
    error = Signal(str)

    def __init__(self, tokens: dict, parent: QObject | None = None):
        super().__init__(parent)
        self.client = SpotifyClient(tokens)
        self._stop = threading.Event()
        self._album_cache: dict[str, list] = {}
        self._cover_cache: dict[str, bytes] = {}
        self._inflight: set[str] = set()
        self._lock = threading.Lock()

    @property
    def display_name(self) -> str:
        return str(self.token_data.get("display_name") or "")

    @property
    def token_data(self) -> dict:
        return self.client.tokens

    def stop(self) -> None:
        self._stop.set()

    def _thread(self, target, *args) -> None:
        threading.Thread(target=target, args=args, daemon=True).start()

    def load_albums(self, limit: int = 24) -> None:
        def work():
            try:
                albums = self.client.saved_albums(limit)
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

    def load_cover(self, url: str) -> None:
        with self._lock:
            cached = self._cover_cache.get(url)
            if cached is not None:
                self.cover_ready.emit(url, cached)
                return
            if url in self._inflight:
                return
            self._inflight.add(url)

        def work():
            try:
                data = self.client.cover_bytes(url)
                with self._lock:
                    self._cover_cache[url] = data
                    self._inflight.discard(url)
                if not self._stop.is_set():
                    self.cover_ready.emit(url, data)
            except Exception:
                with self._lock:
                    self._inflight.discard(url)

        self._thread(work)


class SpotifyAuthFlow(QObject):
    """PKCE authorization on the loopback redirect, off the GUI thread."""

    ready = Signal(dict)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._server: ThreadingHTTPServer | None = None
        self._server_thread: threading.Thread | None = None
        self._thread: threading.Thread | None = None
        self._verifier = ""
        self._state = ""
        self._client_id = ""
        self._event = threading.Event()
        self._result: dict = {}
        self._stopped = False

    def start(self, client_id: str) -> None:
        client_id = (client_id or "").strip()
        if not client_id:
            self.failed.emit("Inserisci il Client ID dell'app Spotify.")
            return
        self._client_id = client_id
        self._verifier, _challenge = make_pkce()
        self._state = secrets.token_urlsafe(24)
        self._result = {}
        self._event.clear()
        self._stopped = False

        try:
            self._server = ThreadingHTTPServer(
                ("127.0.0.1", CALLBACK_PORT), self._handler())
        except OSError:
            self._server = None
            self.failed.emit(
                "Porta 8888 occupata: chiudi l'altra app e riprova.")
            return

        self._server_thread = threading.Thread(
            target=self._server.serve_forever, daemon=True)
        self._server_thread.start()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        QDesktopServices.openUrl(
            QUrl(authorize_url(client_id, self._verifier, self._state)))

    def _handler(self):
        flow = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_error(404)
                    return
                query = {key: values[0] for key, values in
                         parse_qs(parsed.query).items()}
                flow._result = query
                flow._event.set()
                body = (
                    "<!doctype html><meta charset='utf-8'>"
                    "<title>Dynamic Island</title>"
                    "<body style='background:#0d0d0f;color:#ededed;"
                    "font-family:Segoe UI,sans-serif;padding:40px'>"
                    "<h1>Spotify collegato</h1>"
                    "<p>Puoi chiudere questa scheda e tornare a Dynamic "
                    "Island.</p></body>").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler

    def _run(self) -> None:
        try:
            if not self._event.wait(AUTH_TIMEOUT) or self._stopped:
                if not self._stopped:
                    self.failed.emit("Autorizzazione Spotify scaduta.")
                return
            query = self._result
            if query.get("error"):
                self.failed.emit(
                    "Spotify: " + str(query.get("error_description")
                                      or query["error"]))
                return
            if query.get("state") != self._state:
                self.failed.emit("Autorizzazione Spotify non valida.")
                return
            code = query.get("code")
            if not code:
                self.failed.emit("Spotify non ha restituito il codice.")
                return
            tokens = exchange_code(self._client_id, code, self._verifier)
            client = SpotifyClient(tokens)
            profile = client.me()
            tokens = client.tokens
            tokens["display_name"] = str(profile.get("display_name") or "")
            save_tokens(tokens)
            if not self._stopped:
                self.ready.emit(tokens)
        except Exception as exc:
            if not self._stopped:
                self.failed.emit(str(exc))
        finally:
            self._close_server()

    def stop(self) -> None:
        self._stopped = True
        self._event.set()
        self._close_server()

    def _close_server(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
