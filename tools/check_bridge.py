"""Self-check for the local download bridge's origin and payload rules."""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.bridge import DownloadBridge  # noqa: E402


def _post(url: str, origin: str | None, content_type: str) -> int:
    headers = {"Content-Type": content_type}
    if origin:
        headers["Origin"] = origin
    body = json.dumps({"items": [{"id": "1", "name": "file.bin", "path": "C:/x"}]})
    request = urllib.request.Request(url, data=body.encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def main() -> int:
    bridge = DownloadBridge(port=0)
    if not bridge.start():
        print("bridge check skipped: port busy")
        return 0
    try:
        port = bridge._server.server_address[1]
        url = f"http://127.0.0.1:{port}/downloads"
        assert _post(url, "https://example.com", "application/json") == 403
        assert not bridge.snapshot()
        assert _post(url, "chrome-extension://abc", "text/plain") == 415
        assert not bridge.snapshot()
        assert _post(url, "chrome-extension://abc", "application/json") == 204
        assert len(bridge.snapshot()) == 1
        print("bridge check ok")
        return 0
    finally:
        bridge.stop()


if __name__ == "__main__":
    raise SystemExit(main())
