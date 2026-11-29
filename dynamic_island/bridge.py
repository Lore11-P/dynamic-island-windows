from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 8765
STALE_AFTER = 6.0
MAX_BODY = 256 * 1024


class _BridgeHandler(BaseHTTPRequestHandler):
    server_version = "DynamicIslandBridge/1.0"

    def _cors(self) -> None:
        origin = self.headers.get("Origin") or ""
        if origin.startswith("chrome-extension://"):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin") or ""
        return not origin or origin.startswith("chrome-extension://")

    def _empty(self, code: int) -> None:
        self.send_response(code)
        self._cors()
        self.end_headers()

    def do_OPTIONS(self) -> None:  # noqa: N802 - http.server API
        self._empty(204 if self._origin_ok() else 403)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path.split("?", 1)[0] != "/ping":
            self._empty(404)
            return
        if not self._origin_ok():
            self._empty(403)
            return
        body = json.dumps({"ok": True, "app": "dynamic-island"}).encode("utf-8")
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        if self.path.split("?", 1)[0] != "/downloads":
            self._empty(404)
            return
        if not self._origin_ok():
            self._empty(403)
            return
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            self._empty(415)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length < 0 or length > MAX_BODY:
            self._empty(413)
            return
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            data = {}
        items = data.get("items") if isinstance(data, dict) else None
        clean: list[dict] = []
        if isinstance(items, list):
            for item in items[:24]:
                if not isinstance(item, dict):
                    continue
                try:
                    clean.append({
                        "id": str(item.get("id") or "")[:128],
                        "name": str(item.get("name") or "")[:260],
                        "path": str(item.get("path") or "")[:4096],
                        "bytes": max(0, int(item.get("bytes") or 0)),
                        "total": max(0, int(item.get("total") or 0)),
                        "paused": bool(item.get("paused")),
                    })
                except (TypeError, ValueError):
                    continue
        bridge = getattr(self.server, "bridge", None)
        if bridge is not None:
            bridge.set_items(clean)
        self._empty(204)

    def log_message(self, *args) -> None:
        pass


class DownloadBridge:
    """Local endpoint the Chrome extension posts live download state to."""

    def __init__(self, port: int = PORT):
        self._port = int(port)
        self._items: list[dict] = []
        self._at = 0.0
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._port

    @property
    def running(self) -> bool:
        return self._server is not None

    def set_items(self, items: list[dict]) -> None:
        with self._lock:
            self._items = list(items)
            self._at = time.monotonic()

    def snapshot(self, max_age: float = STALE_AFTER) -> list[dict]:
        with self._lock:
            if time.monotonic() - self._at > max_age:
                return []
            return [dict(item) for item in self._items]

    def start(self) -> bool:
        if self._server is not None:
            return True
        try:
            server = ThreadingHTTPServer((HOST, self._port), _BridgeHandler)
        except OSError:
            return False
        server.daemon_threads = True
        server.bridge = self  # type: ignore[attr-defined]
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever, name="download-bridge", daemon=True
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
