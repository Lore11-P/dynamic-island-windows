"""Temporary LAN page to move files between a phone and the island shelf.

The server binds only while a transfer window is open, uses a random token in
the URL path and expires after a short TTL. No Qt code here.

The advertised URL uses the specific bind host when one is configured, and the
detected primary LAN IPv4 only for wildcard binds (0.0.0.0/::). On machines with
multiple NICs, VPNs or virtual adapters the detected address may not be the one
the phone can reach; the user can pick the other address manually. Downloads
are whole-file only: there is no HTTP Range support.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import socket
import tempfile
import threading
import time
import urllib.parse
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import BinaryIO

from . import shelf
from .i18n import language, t

DEFAULT_TTL = 600.0
MAX_UPLOAD = 1024 * 1024 * 1024
NAME_MAX = 180
CHUNK = 256 * 1024
MAX_ROWS = 200
MAX_HANDLERS = 8
HANDLER_TIMEOUT = 10
STOP_WAIT = 1.0
WATCHDOG_POLL = 1.0

_BAD_CHARS = set('<>:"/\\|?*')
_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _clock() -> float:
    """Indirection so the check can fake expiry without touching time."""
    return time.monotonic()


def _lan_ip() -> str:
    """Primary non-loopback IPv4; the UDP connect sends no packets."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def _safe_name(raw: str) -> str:
    """Basename with no control/invalid chars, a sane extension and a length cap."""
    name = raw.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join("_" if ch in _BAD_CHARS else ch for ch in name if ch.isprintable())
    name = name.strip(" .") or "file"
    stem, ext = os.path.splitext(name)
    if len(ext) > 16 or not (ext[1:].isascii() and ext[1:].isalnum()):
        ext = ""
    stem = stem.strip(" .") or "file"
    if stem.split(".")[0].upper() in _RESERVED:
        stem = "_" + stem
    room = max(1, NAME_MAX - len(ext))
    stem = stem[:room].rstrip(" .") or "file"
    return stem + ext


def _claim_name(directory: Path, name: str) -> Path:
    """Reserve a free destination name atomically (O_EXCL), then return it."""
    stem, ext = os.path.splitext(name)
    index = 0
    while True:
        suffix = f" ({index})" if index else ""
        room = max(1, NAME_MAX - len(ext) - len(suffix))
        candidate = directory / (stem[:room].rstrip(" .") + suffix + ext)
        try:
            fd = os.open(
                candidate,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                0o600,
            )
        except FileExistsError:
            index += 1
            continue
        os.close(fd)
        return candidate


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _html_text(value: str) -> str:
    """Escape markup and turn CR/LF into entities, safe in any HTML context."""
    return (
        html.escape(value, quote=True)
        .replace("\r", "&#13;")
        .replace("\n", "&#10;")
    )


def _size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{int(size)} B"


def _disposition(name: str) -> str:
    fallback = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in name
    )
    return (
        f'attachment; filename="{fallback}"; '
        f"filename*=UTF-8''{urllib.parse.quote(name, safe='')}"
    )


def _render(template: str, **values: str) -> str:
    """One pass, so a file name containing {{LEFT}} is never re-expanded."""
    return re.sub(
        r"\{\{([A-Z_]+)\}\}",
        lambda match: str(values.get(match.group(1), match.group(0))),
        template,
    )


class _ClosedError(Exception):
    """Raised when an upload finishes after its session was stopped."""


class TransferServer:
    """LAN upload/download page for the shelf, alive only during a session."""

    def __init__(
        self,
        shelf_dir: str | os.PathLike[str] | None = None,
        ttl: float = DEFAULT_TTL,
        max_bytes: int = MAX_UPLOAD,
        bind_host: str = "0.0.0.0",
        port: int = 0,
    ):
        self.shelf_dir = Path(shelf_dir) if shelf_dir is not None else shelf.SHELF_TMP
        self.max_bytes = max(1, int(max_bytes))
        self.on_upload: Callable[[str], None] | None = None
        self._ttl = max(1.0, float(ttl))
        self._bind_host = bind_host
        self._requested_port = int(port)
        self._port = 0
        self._token = ""
        self._host: str | None = None
        self._deadline = 0.0
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._watchdog: threading.Thread | None = None
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._halt = threading.Event()
        self._closing = False
        self._active = 0
        self._generation = 0

    # -- state ---------------------------------------------------------
    @property
    def port(self) -> int:
        return self._port

    @property
    def token(self) -> str:
        return self._token

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def expired(self) -> bool:
        deadline = self._deadline
        return bool(deadline) and _clock() >= deadline

    def remaining(self) -> float:
        deadline = self._deadline
        return max(0.0, deadline - _clock()) if deadline else 0.0

    def start(self) -> bool:
        with self._lock:
            if self._server is not None:
                return True
            try:
                self.shelf_dir.mkdir(parents=True, exist_ok=True)
                os.chmod(self.shelf_dir, 0o700)
            except OSError:
                pass
            self._sweep_parts()
            try:
                server = _TransferHTTPServer(
                    (self._bind_host, self._requested_port), _TransferHandler
                )
            except OSError:
                return False
            server.transfer = self  # type: ignore[attr-defined]
            self._generation += 1
            generation = self._generation
            self._server = server
            self._token = secrets.token_urlsafe(18)
            self._host = None
            deadline = _clock() + self._ttl
            self._deadline = deadline
            self._port = int(server.server_address[1])
            self._closing = False
            self._halt.clear()
            self._thread = threading.Thread(
                target=server.serve_forever, name="lan-transfer", daemon=True
            )
            self._watchdog = threading.Thread(
                target=self._watchdog_run,
                args=(generation, deadline),
                name="lan-transfer-ttl",
                daemon=True,
            )
            self._thread.start()
            self._watchdog.start()
            return True

    def stop(self) -> None:
        self._shutdown()

    def _shutdown(self, generation: int | None = None) -> None:
        with self._lock:
            if generation is not None and generation != self._generation:
                return
            server = self._server
            thread = self._thread
            watchdog = self._watchdog
            self._server = None
            self._thread = None
            self._watchdog = None
            self._closing = True
            self._generation += 1
            stopped_generation = self._generation
            self._token = ""
            self._deadline = 0.0
            self._halt.set()
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        if watchdog is not None and watchdog is not threading.current_thread():
            watchdog.join(timeout=WATCHDOG_POLL + 1.0)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        with self._idle:
            deadline = time.monotonic() + STOP_WAIT
            while self._active:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._idle.wait(left)
        if server is not None:
            server.close_live()
        with self._lock:
            if self._generation == stopped_generation:
                self._sweep_parts()

    def _watchdog_run(self, generation: int, deadline: float) -> None:
        while True:
            left = deadline - _clock()
            if left <= 0:
                break
            if self._halt.wait(min(WATCHDOG_POLL, max(0.05, left))):
                return
        # Guarded shutdown, so a stale watchdog cannot close a newer session.
        self._shutdown(generation)

    def _sweep_parts(self) -> None:
        try:
            entries = list(self.shelf_dir.iterdir())
        except OSError:
            return
        for path in entries:
            if path.name.startswith(".upload-") and path.name.endswith(".part"):
                _unlink(path)

    def _begin_request(self, token: str) -> int | None:
        """Atomically validate the session token and register the handler."""
        with self._lock:
            if self._closing or not self._token:
                return None
            if not hmac.compare_digest(token.encode("utf-8"), self._token.encode("utf-8")):
                return None
            if self.expired:
                return None
            self._active += 1
            return self._generation

    def _request_finished(self) -> None:
        with self._idle:
            self._active = max(0, self._active - 1)
            if not self._active:
                self._idle.notify_all()

    # -- views ---------------------------------------------------------
    def addresses(self) -> list[str]:
        """Non-loopback IPv4 addresses this machine can advertise."""
        found: list[str] = []

        def add(value: str) -> None:
            if value and not value.startswith("127.") and value not in found:
                found.append(value)

        bind = (self._bind_host or "").strip()
        if bind not in ("", "0.0.0.0", "::", "::0", "0:0:0:0:0:0:0:0"):
            add(bind)
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None,
                                           socket.AF_INET):
                add(str(info[4][0]))
        except OSError:
            pass
        add(_lan_ip())
        return found

    def set_host(self, host: str) -> None:
        value = str(host or "").strip()
        if value:
            self._host = value

    def _advertised_host(self) -> str:
        host = (self._host or self._bind_host or "").strip()
        if host in ("", "0.0.0.0", "::", "::0", "0:0:0:0:0:0:0:0"):
            return _lan_ip()
        if ":" in host and not host.startswith("["):
            return f"[{host}]"
        return host

    def url(self) -> str:
        if self._server is None or not self._token:
            return ""
        return f"http://{self._advertised_host()}:{self._port}/{self._token}/"

    def qr_png(self, url: str | None = None) -> bytes:
        try:
            import qrcode
        except Exception:
            return b""
        try:
            image = qrcode.make(url or self.url())
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            return buffer.getvalue()
        except Exception:
            return b""

    def _all_files(self) -> list[dict]:
        try:
            entries = list(self.shelf_dir.iterdir())
        except OSError:
            return []
        out: list[dict] = []
        for path in entries:
            try:
                if path.name.startswith(".") or path.is_symlink():
                    continue
                if getattr(path, "is_junction", lambda: False)():
                    continue
                if not path.is_file():
                    continue
                size = path.stat().st_size
            except OSError:
                continue
            out.append({
                "id": hashlib.blake2s(path.name.encode("utf-8"), digest_size=8).hexdigest(),
                "name": path.name,
                "size": size,
            })
        out.sort(key=lambda item: item["name"].lower())
        return out

    def files(self) -> list[dict]:
        return self._all_files()[:MAX_ROWS]

    def find_file(self, file_id: str) -> Path | None:
        if not file_id or len(file_id) > 32 or not all(c in "0123456789abcdef" for c in file_id):
            return None
        for item in self._all_files():
            if item["id"] != file_id:
                continue
            path = self.shelf_dir / item["name"]
            try:
                if path.is_file() and not path.is_symlink():
                    if path.resolve().parent == self.shelf_dir.resolve():
                        return path
            except OSError:
                return None
        return None

    def save_upload(
        self,
        raw_name: str,
        stream: BinaryIO,
        length: int,
        generation: int | None = None,
    ) -> dict:
        name = _safe_name(raw_name)
        self.shelf_dir.mkdir(parents=True, exist_ok=True)
        temp: Path | None = None
        destination: Path | None = None
        try:
            fd, temp_name = tempfile.mkstemp(prefix=".upload-", suffix=".part", dir=self.shelf_dir)
            temp = Path(temp_name)
            remaining = int(length)
            with os.fdopen(fd, "wb") as handle:
                while remaining:
                    # Stop reading once the session is closing or past its TTL.
                    if self._closing or self.expired or (
                        generation is not None and generation != self._generation
                    ):
                        raise _ClosedError
                    chunk = stream.read(min(CHUNK, remaining))
                    if not chunk:
                        raise ValueError("incomplete body")
                    handle.write(chunk)
                    remaining -= len(chunk)
            with self._lock:
                if self._closing or self.expired or (
                    generation is not None and generation != self._generation
                ):
                    raise _ClosedError
                destination = _claim_name(self.shelf_dir, name)
                try:
                    os.replace(temp, destination)
                except OSError:
                    _unlink(destination)
                    raise
                temp = None
                callback = self.on_upload if not self._closing else None
            with self._lock:
                deliver = (
                    callback is not None
                    and not self._closing
                    and (generation is None or generation == self._generation)
                )
            if deliver:
                try:
                    callback(str(destination))
                except Exception:
                    pass
        finally:
            if temp is not None:
                _unlink(temp)
        return {"ok": True, "name": destination.name, "size": int(length)}

    def page_html(self) -> str:
        base = _html_text(f"/{self._token}/")
        rows = []
        for item in self.files():
            rows.append(
                f'<li><a href="{base}file/{item["id"]}">'
                f'<span class="name">{_html_text(str(item["name"]))}</span>'
                f'<span class="size">{_size(item["size"])}</span></a></li>'
            )
        listing = "\n".join(rows) or (
            f'<li class="empty">'
            f'{_html_text(t("Nessun file sull\'isola."))}</li>')
        return _render(
            _PAGE,
            LANG=language(),
            TITLE=_html_text(t("Trasferimento")),
            INTRO=_html_text(t("Invia file all'isola o scarica quelli presenti.")),
            CHOOSE=_html_text(t("Scegli un file")),
            DRAG=_html_text(t("oppure trascinalo qui")),
            EXPIRY=_html_text(t("Scade tra")),
            EXPIRY_HINT=_html_text(
                t("chiudi la finestra sull'isola per interrompere.")),
            FILES_TITLE=_html_text(t("File sull'isola")),
            WIFI_HINT=_html_text(
                t("Solo nella stessa rete Wi-Fi. La pagina scade da sola.")),
            CLEAR_WARNING=_html_text(
                t("La connessione non è cifrata (HTTP): usala solo sulla tua rete.")),
            BASE=base,
            LIST=listing,
            LEFT=str(int(self.remaining())),
            JS_SEND=json.dumps(t("Invio"), ensure_ascii=False),
            JS_ERROR=json.dumps(t("Errore:"), ensure_ascii=False),
            JS_TOO_BIG=json.dumps(t("troppo grande"), ensure_ascii=False),
            JS_NET=json.dumps(t("rete"), ensure_ascii=False),
            JS_EXPIRED=json.dumps(t("scaduta"), ensure_ascii=False),
        )


class _TransferHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._slots = threading.BoundedSemaphore(MAX_HANDLERS)
        self._live: set[socket.socket] = set()
        self._live_lock = threading.Lock()

    def process_request(self, request, client_address) -> None:
        if not self._slots.acquire(blocking=False):
            self._reject(request)
            return
        try:
            with self._live_lock:
                self._live.add(request)
            super().process_request(request, client_address)
        except Exception:
            self._forget(request)
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._forget(request)
            self._slots.release()

    def _forget(self, request) -> None:
        with self._live_lock:
            self._live.discard(request)

    def _reject(self, request) -> None:
        body = b'{"ok": false, "error": "busy"}'
        try:
            request.settimeout(1.0)
            request.sendall(
                b"HTTP/1.1 503 Service Unavailable\r\n"
                b"Content-Type: application/json; charset=utf-8\r\n"
                b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n"
                b"Connection: close\r\n\r\n" + body)
        except OSError:
            pass
        finally:
            try:
                request.close()
            except OSError:
                pass

    def close_live(self) -> None:
        with self._live_lock:
            live = list(self._live)
        for request in live:
            try:
                request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def handle_error(self, request, client_address) -> None:
        pass  # never log client addresses, filenames or tracebacks


_PAGE_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src 'self'; img-src 'self' data:; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)


class _TransferHandler(BaseHTTPRequestHandler):
    server_version = "DynamicIslandTransfer/1.0"
    sys_version = ""
    timeout = HANDLER_TIMEOUT

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        routed = self._route()
        if routed is None:
            return
        server, rest, _generation = routed
        try:
            if not rest:
                body = server.page_html().encode("utf-8")
                self.close_connection = True
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", _PAGE_CSP)
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass
            elif len(rest) == 2 and rest[0] == "file":
                self._file(server, rest[1])
            else:
                self._json(404, {"ok": False, "error": "not found"})
        finally:
            server._request_finished()

    def do_PUT(self) -> None:  # noqa: N802 - http.server API
        routed = self._route()
        if routed is None:
            return
        server, rest, generation = routed
        try:
            if len(rest) == 2 and rest[0] == "upload":
                self._receive(server, rest[1], generation)
            else:
                self._json(404, {"ok": False, "error": "not found"})
        finally:
            server._request_finished()

    # -- helpers -------------------------------------------------------
    def _route(self) -> tuple[TransferServer, list[str], int] | None:
        server = getattr(self.server, "transfer", None)
        if server is None:
            self._json(404, {"ok": False, "error": "not found"})
            return None
        raw = urllib.parse.urlsplit(self.path).path
        segments = [urllib.parse.unquote(part) for part in raw.split("/") if part]
        if not segments:
            self._json(403, {"ok": False, "error": "forbidden"})
            return None
        generation = server._begin_request(segments[0])
        if generation is None:
            self._json(403, {"ok": False, "error": "forbidden"})
            return None
        return server, segments[1:], generation

    def _file(self, server: TransferServer, file_id: str) -> None:
        path = server.find_file(file_id)
        if path is None:
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            handle = path.open("rb")
        except OSError:
            self._json(404, {"ok": False, "error": "not found"})
            return
        with handle:
            try:
                size = os.fstat(handle.fileno()).st_size
            except OSError:
                self._json(404, {"ok": False, "error": "not found"})
                return
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", _disposition(path.name))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Accept-Ranges", "none")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'none'")
            self.send_header("Connection", "close")
            self.end_headers()
            sent = 0
            try:
                while sent < size:
                    chunk = handle.read(min(CHUNK, size - sent))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    sent += len(chunk)
            except OSError:
                self.close_connection = True

    def _receive(
        self, server: TransferServer, raw_name: str, generation: int | None = None
    ) -> None:
        if (self.headers.get("Transfer-Encoding") or "").strip():
            self._json(411, {"ok": False, "error": "content-length required"})
            return
        values = self.headers.get_all("Content-Length") or []
        raw = values[0].strip() if len(values) == 1 else ""
        if len(values) != 1 or not raw.isascii() or not raw.isdigit():
            self._json(411, {"ok": False, "error": "content-length required"})
            return
        if len(raw) > 20:
            self.close_connection = True
            self._json(413, {"ok": False, "error": "too large"})
            return
        length = int(raw)
        if length <= 0:
            self._json(400, {"ok": False, "error": "empty body"})
            return
        if length > server.max_bytes:
            self.close_connection = True
            self._json(413, {"ok": False, "error": "too large"})
            return
        try:
            result = server.save_upload(raw_name, self.rfile, length, generation)
        except _ClosedError:
            self._json(503, {"ok": False, "error": "closed"})
            return
        except ValueError:
            if server._closing or server.expired:
                self._json(503, {"ok": False, "error": "closed"})
            else:
                self._json(400, {"ok": False, "error": "incomplete body"})
            return
        except OSError:
            code = 503 if server._closing or server.expired else 500
            self._json(code, {"ok": False, "error": "closed" if code == 503
                              else "write failed"})
            return
        self._json(200, result)

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.close_connection = True
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *args) -> None:
        pass


_PAGE = """<!doctype html>
<html lang="{{LANG}}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dynamic Island · {{TITLE}}</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;padding:24px 16px 48px;background:#0b0b0d;color:#f2f2f4;
  font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:560px;margin:0 auto}
h1{font-size:20px;margin:0 0 4px}
h2{font-size:12px;font-weight:600;color:#9a9aa2;text-transform:uppercase;
  letter-spacing:.08em;margin:28px 0 10px}
p{margin:0}
.sub{color:#9a9aa2}
.expiry{color:#6f6f78;font-size:12px;margin-top:10px}
.drop{display:flex;flex-direction:column;align-items:center;gap:4px;padding:28px 16px;
  margin-top:20px;border:1px dashed #3a3a42;border-radius:14px;background:#141418;
  cursor:pointer;color:#c9c9d1;text-align:center}
.drop.hot,.drop:hover{border-color:#4f8cff;background:#171a22}
.drop strong{font-size:16px;color:#f2f2f4}
.drop input{display:none}
#status{min-height:22px;margin-top:10px;color:#9a9aa2;font-size:13px;text-align:center}
ul{list-style:none;padding:0;margin:0;display:flex;flex-direction:column;gap:8px}
li a{display:flex;justify-content:space-between;gap:12px;padding:12px 14px;
  border-radius:12px;background:#141418;color:#f2f2f4;text-decoration:none}
li a:hover{background:#1b1b21}
.name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.size{color:#7f7f8a;flex:none;font-variant-numeric:tabular-nums}
li.empty{padding:16px;border-radius:12px;background:#121216;color:#7f7f8a;text-align:center}
.hint{color:#55555e;font-size:12px;margin-top:22px;text-align:center}
</style>
</head>
<body>
<main>
<header>
<h1>Dynamic Island</h1>
<p class="sub">{{INTRO}}</p>
<p class="expiry">{{EXPIRY}} <span id="left" data-seconds="{{LEFT}}">--:--</span> ·
  {{EXPIRY_HINT}}</p>
</header>
<label class="drop" id="drop" for="file">
<strong>{{CHOOSE}}</strong>
<span>{{DRAG}}</span>
<input id="file" type="file" multiple>
</label>
<p id="status" role="status"></p>
<h2>{{FILES_TITLE}}</h2>
<ul>{{LIST}}</ul>
<p class="hint">{{WIFI_HINT}}</p>
<p class="hint">{{CLEAR_WARNING}}</p>
</main>
<script>
const base="{{BASE}}", drop=document.getElementById("drop"),
  input=document.getElementById("file"), status=document.getElementById("status");
for(const ev of ["dragenter","dragover"]){
  drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.add("hot")});
}
for(const ev of ["dragleave","drop"]){
  drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.remove("hot")});
}
drop.addEventListener("drop",e=>sendAll(e.dataTransfer.files));
input.addEventListener("change",()=>{sendAll(input.files);input.value=""});
async function sendAll(files){
  for(const file of Array.from(files)){
    status.textContent={{JS_SEND}}+" "+file.name+"…";
    try{await send(file)}catch(err){status.textContent={{JS_ERROR}}+" "+file.name+" ("+err.message+")";return}
  }
  location.reload();
}
function send(file){
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();
    xhr.open("PUT",base+"upload/"+encodeURIComponent(file.name));
    xhr.upload.onprogress=e=>{
      if(e.lengthComputable)status.textContent=file.name+": "+Math.round(e.loaded/e.total*100)+"%";
    };
    xhr.onload=()=>xhr.status===200?resolve():reject(new Error(xhr.status===413?{{JS_TOO_BIG}}:"HTTP "+xhr.status));
    xhr.onerror=()=>reject(new Error({{JS_NET}}));
    xhr.send(file);
  });
}
const left=document.getElementById("left");
let spare=Number(left.dataset.seconds)||0;
function tick(){
  left.textContent=spare>0?Math.floor(spare/60)+":"+String(spare%60).padStart(2,"0"):{{JS_EXPIRED}};
  if(spare>0)spare-=1;
}
tick();setInterval(tick,1000);
</script>
</body>
</html>"""
