"""Self-check for the LAN transfer server: token, upload, download, limits,
lifecycle and page hardening. Loopback only; no real network needed."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island import i18n, transfer  # noqa: E402

HOST = "127.0.0.1"


def _id(name: str) -> str:
    return hashlib.blake2s(name.encode("utf-8"), digest_size=8).hexdigest()


def _request(host: str, port: int, method: str, path: str,
             body: bytes | None = None, headers: dict | None = None,
             timeout: float = 5.0):
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        out = {key.lower(): value for key, value in response.getheaders()}
        return response.status, response.read(), out
    finally:
        conn.close()


def _raw(port: int, data: bytes, timeout: float = 5.0) -> bytes:
    with socket.create_connection((HOST, port), timeout=timeout) as sock:
        sock.sendall(data)
        sock.shutdown(socket.SHUT_WR)
        chunks: list[bytes] = []
        while True:
            try:
                chunk = sock.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)


def _put_raw(port: int, path: str, headers: list[str], body: bytes = b"") -> bytes:
    lines = [f"PUT {path} HTTP/1.1", f"Host: {HOST}:{port}", *headers, "", ""]
    return _raw(port, "\r\n".join(lines).encode("ascii") + body)


def _status(raw: bytes) -> int:
    match = re.match(rb"HTTP/1\.[01] (\d{3})", raw)
    assert match, raw[:120]
    return int(match.group(1))


def _assert_page_headers(headers: dict) -> None:
    assert headers["content-type"].startswith("text/html")
    assert headers["connection"].lower() == "close"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"
    csp = headers["content-security-policy"]
    assert "default-src 'none'" in csp, csp
    assert "frame-ancestors 'none'" in csp, csp
    assert headers["x-content-type-options"] == "nosniff"


def _main_server() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        shelf = Path(tmp)
        calls: list[str] = []
        server = transfer.TransferServer(
            shelf_dir=shelf, ttl=60.0, max_bytes=4096, bind_host=HOST
        )
        server.on_upload = calls.append
        assert server.start(), "transfer server failed to start"
        try:
            port = server.port
            token = server.token
            url = server.url()
            parsed = urllib.parse.urlsplit(url)
            assert parsed.scheme == "http", url
            assert parsed.hostname == HOST, f"advertised {parsed.hostname!r}"
            assert parsed.port == port and port > 0, url
            assert parsed.path == f"/{token}/", url
            assert re.fullmatch(r"[A-Za-z0-9_-]{20,}", token), token

            png = server.qr_png()
            if png:
                assert png.startswith(b"\x89PNG\r\n\x1a\n"), "qr is not a PNG"
                assert server.qr_png(url) == png
            else:
                print("qr skipped: qrcode not available")

            status, body, headers = _request(parsed.hostname, parsed.port,
                                             "GET", f"/{token}/")
            assert status == 200, status
            _assert_page_headers(headers)
            page = body.decode("utf-8")
            assert 'type="file"' in page and "PUT" in page and "upload/" in page
            assert "cdn." not in page.lower(), "page must be self-contained"
            assert "http://" not in page.lower() and "https://" not in page.lower()
            assert "token=" not in page.lower()

            status, body, _ = _request(
                parsed.hostname, parsed.port, "PUT",
                f"/{token}/upload/note.txt", b"hello",
            )
            assert status == 200, status
            data = json.loads(body)
            assert data == {"ok": True, "name": "note.txt", "size": 5}, data
            assert calls == [str(shelf / "note.txt")], calls
            assert (shelf / "note.txt").read_bytes() == b"hello"

            status, body, _ = _request(
                parsed.hostname, parsed.port, "PUT",
                f"/{token}/upload/note.txt", b"two",
            )
            assert status == 200, status
            assert json.loads(body)["name"] == "note (1).txt"
            assert (shelf / "note (1).txt").read_bytes() == b"two"
            assert len(calls) == 2

            tricky = "o'brien & ünï.txt"
            status, body, _ = _request(
                parsed.hostname, parsed.port, "PUT",
                f"/{token}/upload/{urllib.parse.quote(tricky)}", b"tricky",
            )
            assert status == 200, (status, body)
            assert json.loads(body)["name"] == tricky, json.loads(body)
            status, body, _ = _request(parsed.hostname, parsed.port,
                                       "GET", f"/{token}/")
            page = body.decode("utf-8")
            assert "o&#x27;brien &amp; ünï.txt" in page
            assert page.count(token) == len(server.files()) + 1, "token only in URLs"

            status, payload, headers = _request(
                parsed.hostname, parsed.port, "GET",
                f"/{token}/file/{_id('note.txt')}",
                headers={"Range": "bytes=0-1"},
            )
            assert status == 200, status
            assert payload == b"hello", payload
            assert headers["content-length"] == "5"
            assert headers["accept-ranges"] == "none"
            assert headers["connection"].lower() == "close"
            assert headers["x-frame-options"] == "DENY"
            assert headers["referrer-policy"] == "no-referrer"
            assert headers["content-security-policy"] == "default-src 'none'"
            assert headers["content-disposition"].startswith("attachment")
            assert "filename*=UTF-8''note.txt" in headers["content-disposition"]

            # Uploaded names are sanitized; page names are escaped in every context.
            assert transfer._safe_name("a<b>c\r\nd.txt") == "a_b_cd.txt"
            assert transfer._safe_name('a"b.txt') == "a_b.txt"
            assert transfer._html_text('a\r\n<b>"c"\'') == (
                "a&#13;&#10;&lt;b&gt;&quot;c&quot;&#x27;"
            )
            server.files = lambda: [{
                "id": "0123456789abcdef",
                "name": '"><script>alert(1)</script>\r\n\'x\'',
                "size": 1,
            }]
            try:
                hostile = server.page_html()
            finally:
                del server.files
            assert "<script>alert" not in hostile
            assert "&lt;script&gt;alert(1)&lt;/script&gt;" in hostile
            assert "&#13;&#10;" in hostile
            assert "&#x27;x&#x27;" in hostile
            assert '"><script' not in hostile

            status, _, _ = _request(parsed.hostname, parsed.port, "GET", "/wrong-token/")
            assert status == 403, status
            status, _, headers = _request(parsed.hostname, parsed.port,
                                          "GET", "/wrong-token/")
            assert status == 403
            assert headers["x-frame-options"] == "DENY"
            status, _, _ = _request(parsed.hostname, parsed.port,
                                    "PUT", "/upload/x.txt", b"x")
            assert status == 403, status

            status, body, _ = _request(
                parsed.hostname, parsed.port, "PUT",
                f"/{token}/upload/..%2F..%2Fevil.txt", b"bad",
            )
            assert status == 200, status
            assert json.loads(body)["name"] == "evil.txt"
            assert (shelf / "evil.txt").is_file()
            assert not (shelf.parent / "evil.txt").exists()
            status, _, _ = _request(parsed.hostname, parsed.port, "GET",
                                    f"/{token}/file/..%2F..%2Fnote.txt")
            assert status == 404, status
            status, _, _ = _request(parsed.hostname, parsed.port, "GET",
                                    f"/{token}/file/2f2e2e2f")
            assert status == 404, status

            status, _, _ = _request(
                parsed.hostname, parsed.port, "PUT",
                f"/{token}/upload/big.bin", b"x" * 5000,
            )
            assert status == 413, status
            assert not (shelf / "big.bin").exists()
            status, _, _ = _request(
                parsed.hostname, parsed.port, "PUT",
                f"/{token}/upload/empty.bin", b"",
            )
            assert status == 400, status

            # Strict Content-Length: one all-digit header, no duplicates.
            for bad in ("Content-Length: +5", "Content-Length: 1_0",
                        "Content-Length: 5, 5"):
                raw = _put_raw(port, f"/{token}/upload/bad.txt", [bad], b"hello")
                assert _status(raw) == 411, (bad, raw[:120])
            raw = _put_raw(
                port, f"/{token}/upload/bad.txt",
                ["Content-Length: 5", "Content-Length: 5"], b"hello",
            )
            assert _status(raw) == 411, raw[:120]
            raw = _put_raw(
                port, f"/{token}/upload/bad.txt",
                ["Transfer-Encoding: chunked"], b"0\r\n\r\n",
            )
            assert _status(raw) == 411, raw[:120]
            raw = _put_raw(port, f"/{token}/upload/bad.txt", [], b"")
            assert _status(raw) == 411, raw[:120]
            assert not (shelf / "bad.txt").exists()

            raw = _put_raw(
                port, f"/{token}/upload/incomplete.bin",
                ["Content-Length: 10"], b"abc",
            )
            assert _status(raw) == 400, raw[:120]
            assert not (shelf / "incomplete.bin").exists()
            assert not list(shelf.glob(".upload-*.part"))

            # A download must stop exactly at the advertised Content-Length even
            # if the file grows while it is being sent.
            big = shelf / "growing.bin"
            big.write_bytes(b"A" * (3 * 1024 * 1024))
            declared = big.stat().st_size
            with socket.create_connection((HOST, port), timeout=10) as sock:
                sock.sendall(
                    (
                        f"GET /{token}/file/{_id('growing.bin')} HTTP/1.1\r\n"
                        f"Host: {HOST}:{port}\r\n\r\n"
                    ).encode("ascii")
                )
                sock.settimeout(10)
                head = b""
                while b"\r\n\r\n" not in head:
                    chunk = sock.recv(65536)
                    if not chunk:
                        raise AssertionError("no download headers")
                    head += chunk
                raw_head, body = head.split(b"\r\n\r\n", 1)
                match = re.search(rb"Content-Length:\s*(\d+)", raw_head, re.I)
                assert match, raw_head
                assert int(match.group(1)) == declared
                with big.open("ab") as handle:
                    handle.write(b"EXTRA")
                assert big.stat().st_size == declared + 5
                while len(body) < declared:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    body += chunk
                assert len(body) == declared, (len(body), declared)
                sock.settimeout(1.0)
                extra = b""
                while True:
                    try:
                        chunk = sock.recv(65536)
                    except (OSError, socket.timeout):
                        break
                    if not chunk:
                        break
                    extra += chunk
                assert extra == b"", extra
        finally:
            server.stop()

        assert not server.running
        assert server.token == "" and server.url() == ""
        try:
            socket.create_connection((HOST, port), timeout=0.5).close()
        except OSError:
            pass
        else:
            raise AssertionError("server still accepts connections after stop")

        assert server.start(), "restart failed"
        try:
            assert server.token and server.token != token
            assert server.url().startswith(f"http://{HOST}:")
        finally:
            server.stop()


def _in_flight_stop() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        shelf = Path(tmp)
        calls: list[str] = []
        server = transfer.TransferServer(shelf_dir=shelf, ttl=30.0, bind_host=HOST)
        server.on_upload = calls.append
        assert server.start()
        port, token = server.port, server.token
        sock = socket.create_connection((HOST, port), timeout=5)
        try:
            sock.sendall(
                (
                    f"PUT /{token}/upload/slow.bin HTTP/1.1\r\n"
                    f"Host: {HOST}:{port}\r\n"
                    "Content-Length: 10\r\n\r\n"
                ).encode("ascii") + b"abc"
            )
            deadline = time.monotonic() + 3.0
            while not server._active and time.monotonic() < deadline:
                time.sleep(0.005)
            assert server._active, "request did not reach the handler"
            stopper = threading.Thread(target=server.stop, daemon=True)
            stopper.start()
            deadline = time.monotonic() + 3.0
            while not server._closing and time.monotonic() < deadline:
                time.sleep(0.005)
            assert server._closing, "stop did not close the session"
            sock.sendall(b"defghij")
            sock.shutdown(socket.SHUT_WR)
            sock.settimeout(5)
            raw = b""
            while True:
                try:
                    chunk = sock.recv(65536)
                except OSError:
                    break
                if not chunk:
                    break
                raw += chunk
        finally:
            sock.close()
        stopper.join(timeout=8)
        assert not stopper.is_alive(), "stop hung on an in-flight upload"
        assert raw, "in-flight upload got no response"
        assert calls == [], f"callback after stop: {calls}"
        assert not (shelf / "slow.bin").exists()
        assert not list(shelf.glob(".upload-*.part")), "part file survived stop"
        assert not server.running
        if raw:
            assert _status(raw) == 503, raw[:120]


def _expiry_watchdog() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        server = transfer.TransferServer(shelf_dir=tmp, ttl=1.0, bind_host=HOST)
        assert server.start()
        watchdog = server._watchdog
        port = server.port
        assert watchdog is not None
        watchdog.join(timeout=4.0)
        assert not watchdog.is_alive(), "TTL watchdog did not finish"
        assert not server.running, "TTL watchdog did not stop the listener"
        assert server.token == "" and server.url() == ""
        try:
            socket.create_connection((HOST, port), timeout=0.5).close()
        except OSError:
            pass
        else:
            raise AssertionError("expired server still accepts connections")
        server.stop()

        assert server.start(), "restart after expiry failed"
        restarted = server._watchdog
        assert restarted is not None and restarted is not watchdog
        restarted.join(timeout=4.0)
        assert not restarted.is_alive(), "restarted watchdog did not finish"
        assert not server.running, "restarted watchdog did not stop the listener"
        server.stop()


def _expired_gate() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        server = transfer.TransferServer(shelf_dir=tmp, ttl=30.0, bind_host=HOST)
        assert server.start()
        server._halt.set()  # freeze the watchdog so the listener stays up
        real_clock = transfer._clock
        transfer._clock = lambda: real_clock() + 10_000
        try:
            assert server.expired
            status, _, _ = _request(HOST, server.port, "GET", f"/{server.token}/")
            assert status == 403, status
        finally:
            transfer._clock = real_clock
            server.stop()


def _many_files_lookup() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        shelf = Path(tmp)
        for index in range(205):
            (shelf / f"f{index:03d}.txt").write_bytes(str(index).encode("ascii"))
        server = transfer.TransferServer(shelf_dir=shelf, ttl=30.0, bind_host=HOST)
        assert server.start()
        try:
            assert len(server.files()) == transfer.MAX_ROWS
            target = "f204.txt"  # beyond the page cap, still downloadable
            found = server.find_file(_id(target))
            assert found == shelf / target, found
            status, payload, _ = _request(
                HOST, server.port, "GET", f"/{server.token}/file/{_id(target)}"
            )
            assert status == 200, status
            assert payload == b"204"
            assert server.page_html().count('<span class="name">') == transfer.MAX_ROWS
        finally:
            server.stop()


def _name_race() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        shelf = Path(tmp)
        calls_one: list[str] = []
        calls_two: list[str] = []
        one = transfer.TransferServer(shelf_dir=shelf, ttl=30.0, bind_host=HOST)
        two = transfer.TransferServer(shelf_dir=shelf, ttl=30.0, bind_host=HOST)
        one.on_upload = calls_one.append
        two.on_upload = calls_two.append
        assert one.start() and two.start()
        results: list[tuple[int, bytes]] = []
        barrier = threading.Barrier(2)

        def upload(server: transfer.TransferServer, payload: bytes) -> None:
            barrier.wait(timeout=5)
            status, body, _ = _request(
                HOST, server.port, "PUT",
                f"/{server.token}/upload/race.txt", payload,
            )
            results.append((status, body))

        threads = [
            threading.Thread(target=upload, args=(one, b"one")),
            threading.Thread(target=upload, args=(two, b"two")),
        ]
        try:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=10)
            assert all(not thread.is_alive() for thread in threads)
            assert [status for status, _ in results] == [200, 200], results
            names = sorted(item.name for item in shelf.glob("race*"))
            assert names == ["race (1).txt", "race.txt"], names
            assert {item.read_bytes() for item in shelf.glob("race*")} == {
                b"one", b"two",
            }
            assert len(calls_one) == 1 and len(calls_two) == 1
        finally:
            one.stop()
            two.stop()


def _part_sweep() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        shelf = Path(tmp)
        stale = shelf / ".upload-dead.part"
        stale.write_bytes(b"junk")
        keep = shelf / "keep.txt"
        keep.write_bytes(b"keep")
        server = transfer.TransferServer(shelf_dir=shelf, ttl=30.0, bind_host=HOST)
        assert server.start()
        assert not stale.exists(), "start did not sweep a stale part file"
        stale = shelf / ".upload-dead2.part"
        stale.write_bytes(b"junk")
        other = shelf / ".other.part"
        other.write_bytes(b"junk")
        server.stop()
        assert not stale.exists(), "stop did not sweep a stale part file"
        assert other.exists(), "stop removed a non-transfer file"
        assert keep.read_bytes() == b"keep"


def _connection_cap() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        server = transfer.TransferServer(shelf_dir=tmp, ttl=30.0, bind_host=HOST)
        assert server.start()
        sockets: list[socket.socket] = []
        try:
            baseline = threading.active_count()
            for _ in range(24):
                sockets.append(socket.create_connection((HOST, server.port), timeout=2))
            deadline = time.monotonic() + 1.0
            delta = 0
            while time.monotonic() < deadline:
                delta = threading.active_count() - baseline
                if delta >= 24:
                    break
                time.sleep(0.02)
            assert delta <= 16, f"{delta} handler threads for 24 idle sockets"
        finally:
            for item in sockets:
                try:
                    item.close()
                except OSError:
                    pass
            time.sleep(0.2)
            server.stop()
    print("connection cap ok")


def _ttl_in_flight() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        server = transfer.TransferServer(shelf_dir=tmp, ttl=1.0, bind_host=HOST)
        assert server.start()
        sock = socket.create_connection((HOST, server.port), timeout=10)
        try:
            sock.sendall((
                f"PUT /{server.token}/upload/slow.bin HTTP/1.1\r\n"
                f"Host: {HOST}:{server.port}\r\n"
                "Content-Length: 100\r\n\r\nabc"
            ).encode("ascii"))
            deadline = time.monotonic() + 6.0
            while server.running and time.monotonic() < deadline:
                time.sleep(0.02)
            assert not server.running, "TTL watchdog did not stop the server"
            sock.settimeout(2.0)
            try:
                data = sock.recv(65536)
            except TimeoutError as exc:
                raise AssertionError(
                    "expired session left an in-flight upload socket open") from exc
            except ConnectionResetError:
                data = b""
            assert data == b"" or _status(data) == 503, data[:80]
        finally:
            sock.close()
            server.stop()
    print("ttl in-flight ok")


def _huge_content_length() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        server = transfer.TransferServer(shelf_dir=tmp, ttl=30.0, bind_host=HOST)
        assert server.start()
        try:
            with socket.create_connection((HOST, server.port), timeout=3) as sock:
                sock.sendall((
                    f"PUT /{server.token}/upload/huge.bin HTTP/1.1\r\n"
                    f"Host: {HOST}\r\nContent-Length: {'9' * 5000}\r\n\r\n"
                ).encode("ascii"))
                sock.settimeout(2)
                raw = sock.recv(65536)
            assert raw and _status(raw) in (400, 411, 413), raw[:120]
        finally:
            server.stop()
    print("huge content-length ok")


def _page_i18n_and_placeholder() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        shelf = Path(tmp)
        name = "a{{LEFT}}b.txt"
        (shelf / name).write_bytes(b"x")
        server = transfer.TransferServer(shelf_dir=shelf, ttl=30.0, bind_host=HOST)
        assert server.start()
        i18n.set_language("en")
        try:
            page = server.page_html()
            assert name in page, "file name collided with a page placeholder"
            assert "Choose a file" in page and "Scade tra" not in page
            assert "Expires in" in page
            assert "not encrypted" in page, "cleartext LAN warning missing"
        finally:
            i18n.set_language("it")
            server.stop()
    print("page i18n/placeholder ok")


def main() -> int:
    assert transfer.TransferServer(bind_host=HOST)._advertised_host() == HOST
    assert transfer.TransferServer(bind_host="::1")._advertised_host() == "[::1]"
    real_lan_ip = transfer._lan_ip
    transfer._lan_ip = lambda: "192.0.2.50"
    try:
        wildcard = transfer.TransferServer(bind_host="0.0.0.0")
        assert wildcard._advertised_host() == "192.0.2.50"
    finally:
        transfer._lan_ip = real_lan_ip

    _main_server()
    _in_flight_stop()
    _expiry_watchdog()
    _expired_gate()
    _many_files_lookup()
    _name_race()
    _part_sweep()
    _connection_cap()
    _ttl_in_flight()
    _huge_content_length()
    _page_i18n_and_placeholder()

    print("transfer check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
