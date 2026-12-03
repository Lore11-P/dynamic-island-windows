"""Local approval server: lets the island allow/deny coding-agent tool calls.

The agent-side hook POSTs a summarized request and blocks until the user
answers or the timeout expires. Nothing is executed here and no tool input is
written to disk; the only file is the per-run token shared with the hook.
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Signal

from .. import config

HOST = "127.0.0.1"
PORT = 8766
MAX_BODY = 64 * 1024
MAX_PENDING = 5
MAX_TIMEOUT_S = 300.0
TOKEN_HEADER = "X-Approval-Token"
TIMEOUT_HEADER = "X-Approval-Timeout"
SUMMARY_MAX = 200
DETAILS_MAX = 1000


@dataclass
class _Pending:
    id: str
    source: str
    tool: str
    summary: str
    details: str
    cwd: str
    created: float
    timeout_s: float
    event: threading.Event = field(default_factory=threading.Event, repr=False)
    decision: str | None = None
    reason: str = ""


def _text(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _details_text(value, limit: int) -> str:
    """Clip while preserving line breaks: the user must see the real command."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


class _ApprovalServer(ThreadingHTTPServer):
    """Loopback server that refuses a busy port instead of sharing it."""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(
                    socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


class _ApprovalHandler(BaseHTTPRequestHandler):
    server_version = "DynamicIslandApprovals/1.0"

    def _reply(self, code: int, payload: dict | None = None) -> None:
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        try:
            self.send_response(code)
            if payload is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)
        except OSError:
            pass

    def _app(self):
        return getattr(self.server, "approvals", None)

    def _allowed(self) -> bool:
        # Browsers always send Origin; the hook never does. A custom header
        # also forces a CORS preflight this server never grants.
        if self.headers.get("Origin"):
            return False
        host = (self.headers.get("Host") or "").strip().lower()
        hostname = host.rsplit(":", 1)[0] if ":" in host and not host.endswith("]") else host
        if hostname.startswith("[") and hostname.endswith("]"):
            hostname = hostname[1:-1]
        if hostname not in ("127.0.0.1", "localhost"):
            return False
        app = self._app()
        supplied = self.headers.get(TOKEN_HEADER) or ""
        return (app is not None
                and hmac.compare_digest(supplied.encode("utf-8", "replace"),
                                        app.token.encode("utf-8")))

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        try:
            self._get()
        except Exception:
            self._reply(500, {"error": "internal"})

    def _get(self) -> None:
        path = urlsplit(self.path).path
        if path not in ("/health", "/pending"):
            self._reply(404)
            return
        if not self._allowed():
            self._reply(403)
            return
        app = self._app()
        if path == "/health":
            self._reply(200, {"ok": True, "app": "dynamic-island",
                              "pending": len(app.pending_list())})
        else:
            self._reply(200, {"items": app.pending_list()})

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        try:
            self._post()
        except Exception:
            self._reply(500, {"error": "internal"})

    def _drain(self, length: int) -> None:
        """Read and discard a request body so an early reply is not reset."""
        remaining = length
        while remaining > 0:
            try:
                chunk = self.rfile.read(min(remaining, 16 * 1024))
            except OSError:
                return
            if not chunk:
                return
            remaining -= len(chunk)

    def _post(self) -> None:
        if urlsplit(self.path).path != "/request":
            self._reply(404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._reply(400, {"error": "bad content length"})
            return
        if length <= 0:
            self._reply(400, {"error": "empty body"})
            return
        if length > MAX_BODY:
            self._drain(min(length, MAX_BODY + 4096))
            self._reply(413, {"error": "body too large"})
            return
        try:
            raw = self.rfile.read(length)
        except OSError:
            return
        if not self._allowed():
            self._reply(403)
            return
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._reply(400, {"error": "invalid json"})
            return
        if not isinstance(data, dict):
            self._reply(400, {"error": "invalid request"})
            return
        tool = _text(data.get("tool"), 80)
        if not tool:
            self._reply(400, {"error": "tool required"})
            return
        app = self._app()
        item = app.enqueue(
            source=_text(data.get("source"), 64) or "agent",
            tool=tool,
            summary=_text(data.get("summary"), SUMMARY_MAX) or tool,
            details=_details_text(data.get("details"), DETAILS_MAX),
            cwd=_text(data.get("cwd"), 500),
            timeout_s=app.timeout_for(self.headers.get(TIMEOUT_HEADER)),
        )
        if item is None:
            self._reply(429, {"error": "queue full"})
            return
        decision, reason = app.wait(item)
        self._reply(200, {"id": item.id, "decision": decision, "reason": reason})

    def log_message(self, *args) -> None:
        pass


class ApprovalProvider(QObject):
    """Thread-safe local approval queue with a loopback-only HTTP server."""

    updated = Signal(object)
    started = Signal()
    stopped = Signal()

    def __init__(self, cfg: dict):
        super().__init__()
        try:
            port = int(cfg.get("approvals_port", PORT))
        except (TypeError, ValueError):
            port = PORT
        self._port = port if 0 <= port <= 65535 else PORT
        try:
            timeout = float(cfg.get("approvals_timeout_s", 240))
        except (TypeError, ValueError):
            timeout = 240.0
        self._timeout = max(0.05, min(MAX_TIMEOUT_S, timeout))
        self._token = secrets.token_urlsafe(24)
        self._token_path = config.DATA_DIR / "approvals.token"
        self._url_path = config.DATA_DIR / "approvals.url"
        self._discovery_path = config.DATA_DIR / "approvals.json"
        self._pending: list[_Pending] = []
        self._lock = threading.Lock()
        self._closing = threading.Event()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._owns_discovery = False
        self._log = lambda *a: None
        self.error = ""

    @property
    def token(self) -> str:
        return self._token

    @property
    def token_path(self) -> Path:
        return self._token_path

    @property
    def port(self) -> int:
        server = self._server
        return int(server.server_address[1]) if server is not None else self._port

    @property
    def running(self) -> bool:
        return self._server is not None

    def set_logger(self, fn) -> None:
        self._log = fn

    def timeout_for(self, raw: str | None = None) -> float:
        """Configured timeout, optionally shortened by the hook's own budget."""
        if raw:
            try:
                return min(self._timeout, max(0.2, float(raw)))
            except (TypeError, ValueError):
                pass
        return self._timeout

    def pending_list(self) -> list[dict]:
        with self._lock:
            items = list(self._pending)
        now = time.time()
        return [{
            "id": item.id,
            "source": item.source,
            "tool": item.tool,
            "summary": item.summary,
            "details": item.details,
            "cwd": item.cwd,
            "created": item.created,
            "waiting_s": round(max(0.0, now - item.created), 1),
            "timeout_s": item.timeout_s,
        } for item in items]

    def enqueue(self, source: str, tool: str, summary: str, details: str,
                cwd: str, timeout_s: float) -> _Pending | None:
        """Queue a request; None when the queue is full or stopping."""
        with self._lock:
            if self._closing.is_set() or len(self._pending) >= MAX_PENDING:
                return None
            item = _Pending(
                id=secrets.token_hex(8),
                source=source,
                tool=tool,
                summary=summary,
                details=details,
                cwd=cwd,
                created=time.time(),
                timeout_s=timeout_s,
            )
            self._pending.append(item)
        self._emit()
        return item

    def wait(self, item: _Pending) -> tuple[str, str]:
        """Block the calling HTTP thread until resolved or timed out."""
        item.event.wait(item.timeout_s)
        removed = False
        with self._lock:
            if item.decision is None:
                item.decision = "timeout"
                item.reason = "no decision before timeout"
                if item in self._pending:
                    self._pending.remove(item)
                    removed = True
            decision, reason = item.decision, item.reason
        if removed:
            self._emit()
        return decision, reason

    def resolve(self, request_id: str, allow: bool | str, reason: str = "") -> bool:
        if isinstance(allow, str):
            allow = allow.lower() == "allow"
        with self._lock:
            item = next((p for p in self._pending if p.id == request_id), None)
            if item is None:
                return False
            self._pending.remove(item)
            item.decision = "allow" if allow else "deny"
            item.reason = _text(reason, 200) or ("approved in Dynamic Island"
                                                 if allow else "denied in Dynamic Island")
            item.event.set()
        self._emit()
        return True

    def deny_all(self, reason: str = "denied in Dynamic Island") -> int:
        with self._lock:
            items = self._pending
            self._pending = []
            for item in items:
                item.decision = "deny"
                item.reason = reason
                item.event.set()
        if items:
            self._emit()
        return len(items)

    def start(self) -> bool:
        if self._server is not None:
            return True
        self._closing.clear()
        self.error = ""
        try:
            server = _ApprovalServer((HOST, self._port), _ApprovalHandler)
        except OSError as exc:
            self.error = str(exc) or "bind failed"
            self._log(f"approvals server unavailable: {exc}")
            return False
        server.approvals = self  # type: ignore[attr-defined]
        self._server = server
        self._write_token()
        self._write_discovery()
        self._thread = threading.Thread(
            target=server.serve_forever, name="approvals", daemon=True
        )
        self._thread.start()
        self.started.emit()
        return True

    def stop(self) -> None:
        """Unblock waiting hooks with ``timeout`` and shut the server down.

        Call from the UI thread: ``shutdown()`` waits for the server loop.
        """
        if self._server is None:
            self._remove_discovery()
            return
        self._closing.set()
        with self._lock:
            items = self._pending
            self._pending = []
            for item in items:
                item.decision = "timeout"
                item.reason = "server stopped"
                item.event.set()
        server, self._server = self._server, None
        if items:
            self._emit()
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(2.0)
        self._remove_discovery()
        self.stopped.emit()

    def _write_private(self, path: Path, text: str) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        except OSError as exc:
            self._log(f"approvals file not written: {exc}")

    def _write_token(self) -> None:
        self._write_private(self._token_path, self._token)

    def _write_discovery(self) -> None:
        url = f"http://{HOST}:{self.port}"
        self._write_private(self._url_path, url)
        self._write_private(self._discovery_path, json.dumps({
            "url": url,
            "port": self.port,
        }))
        self._owns_discovery = True

    def _remove_discovery(self) -> None:
        if not self._owns_discovery:
            return
        self._owns_discovery = False
        for path in (self._url_path, self._discovery_path):
            try:
                path.unlink()
            except OSError:
                pass

    def _emit(self) -> None:
        try:
            self.updated.emit(self.pending_list())
        except Exception:
            pass
