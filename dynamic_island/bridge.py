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
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _empty(self, code: int) -> None:
        self.send_response(code)
        self._cors()
        self.end_headers()

    def do_OPTIONS(self) -> None:  # noqa: N802 - http.server API
        self._empty(204)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path.split("?", 1)[0] != "/ping":
            self._empty(404)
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
        try:
            length = min(int(self.headers.get("Content-Length") or 0), MAX_BODY)
        except ValueError:
            length = 0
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
                        "id": str(item.get("id") or ""),
                        "name": str(item.get("name") or ""),
                        "path": str(item.get("path") or ""),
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
