"""Self-check for version compare, release parsing, download and packaging.

No network and no real downloads: _api_json/_urlopen are replaced by fakes.
"""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import threading
import urllib.error
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island import config, updater  # noqa: E402
from dynamic_island.version import REPO, __version__  # noqa: E402

GH = (f"https://github.com/{REPO}/releases/download/v9.9.9/"
      "DynamicIsland-9.9.9-setup.exe")
OBJECT = "https://objects.githubusercontent.com/github-production-release-asset/x"
DIGEST = "sha256:" + "a" * 64


def _release(tag: str, assets=(), body: str = "", digest: str = DIGEST) -> dict:
    return {
        "tag_name": tag,
        "html_url": f"https://github.com/{REPO}/releases/{tag}",
        "body": body,
        "assets": [
            {
                "name": name,
                "browser_download_url":
                    f"https://github.com/{REPO}/releases/download/{tag}/{name}",
                "size": len(name),
                "digest": digest,
            }
            for name in assets
        ],
    }


class _FakeResponse:
    def __init__(self, payload: bytes, headers=None, fail_after: int | None = None,
                 url: str = OBJECT):
        self._payload = payload
        self._pos = 0
        self.headers = {} if headers is None else headers
        self._fail_after = fail_after
        self._reads = 0
        self._url = url
        self.read_sizes: list[int] = []

    def read(self, size: int = -1) -> bytes:
        if self._fail_after is not None and self._reads >= self._fail_after:
            raise OSError("connection reset")
        self._reads += 1
        self.read_sizes.append(size)
        end = len(self._payload) if size is None or size < 0 else self._pos + size
        chunk = self._payload[self._pos:end]
        self._pos += len(chunk)
        return chunk

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _info(payload: bytes, name: str = "DynamicIsland-1.2.3-setup.exe") -> dict:
    return {
        "asset_url": GH,
        "asset_name": name,
        "size": len(payload),
        "asset_digest": "sha256:" + hashlib.sha256(payload).hexdigest(),
    }


def check_constants() -> None:
    assert __version__ == "1.0.0", __version__
    assert REPO == "Lore11-P/dynamic-island-windows", REPO
    assert REPO in updater.API_URL and REPO in updater.RELEASES_URL
    assert updater.CHUNK == 256 * 1024
    assert updater.MAX_BYTES == 500 * 1024 * 1024
    assert updater.READ_TIMEOUT == 30
    assert updater.TOTAL_TIMEOUT > updater.READ_TIMEOUT
    assert "github.com" in updater.ALLOWED_HOSTS
    assert "objects.githubusercontent.com" in updater.ALLOWED_HOSTS
    assert "release-assets.githubusercontent.com" in updater.ALLOWED_HOSTS


def check_versions() -> None:
    cases = (
        ("1.0.0", "1.0.0", False),
        ("1.0.0", "v1.0.0", False),
        ("1.0", "1.0.0", False),
        ("1.0.0", "1.0.1", True),
        ("1.2.3", "1.2.4", True),
        ("1.2.3", "v1.2.3-rc1", False),
        ("1.2.3", "1.2.4-rc1", True),
        ("1.10", "1.9.9", False),
        ("1.9.9", "1.10", True),
        ("1.2.3.4", "1.2.3.5", True),
        ("1.2.3.4", "1.2.3.4", False),
        ("1.0.0-rc2", "1.0.0-rc3", True),
        ("1.0.0-rc10", "1.0.0-rc2", False),
        ("1.0.0-rc1", "1.0.0", True),
        ("1.0.0", "1.0.0-rc1", False),
        ("1.0.0-beta", "1.0.0-rc1", True),
        ("1.0.0+build2", "1.0.0", False),
    )
    for current, latest, expected in cases:
        assert updater.is_newer(current, latest) is expected, (current, latest)


def check_release_parsing() -> None:
    updater._api_json = lambda url: _release(
        "v1.2.3", ("DynamicIsland-1.2.3.zip",), body="notes")
    release = updater.latest_release()
    assert release is not None
    assert release["version"] == "1.2.3"
    assert release["tag"] == "v1.2.3"
    assert release["notes"] == "notes"
    assert release["assets"][0]["name"] == "DynamicIsland-1.2.3.zip"
    assert release["assets"][0]["digest"] == DIGEST
    assert release["url"].startswith(f"https://github.com/{REPO}/")

    updater._api_json = lambda url: {"tag_name": ""}
    assert updater.latest_release() is None
    updater._api_json = lambda url: ["not", "a", "dict"]
    assert updater.latest_release() is None


def check_answer(tag: str, assets, current: str = "1.0.0") -> dict:
    updater._api_json = lambda url: _release(tag, assets)
    return updater.check(current)


def check_assets() -> None:
    info = check_answer("v1.2.3", (
        "DynamicIsland-1.2.3.zip",
        "DynamicIsland-1.2.3-setup.exe",
        "DynamicIsland-1.2.3-install.msi",
    ))
    assert info["available"] is True
    assert info["version"] == "1.2.3"
    assert info["asset_name"] == "DynamicIsland-1.2.3-setup.exe", info["asset_name"]
    assert info["asset_url"].endswith("DynamicIsland-1.2.3-setup.exe")
    assert info["asset_digest"] == DIGEST
    assert info["error"] is None

    info = check_answer("v1.2.3", ("DynamicIsland-1.2.3.zip",))
    assert info["available"] is True
    assert info["asset_url"] is None
    assert info["asset_name"] == ""
    assert info["url"].endswith("/releases/v1.2.3")

    info = check_answer("v1.2.3", ("DynamicIsland-1.2.3-install.msi",))
    assert info["asset_name"] == "DynamicIsland-1.2.3-install.msi"

    info = check_answer("v1.0.0", ("DynamicIsland-1.0.0-setup.exe",))
    assert info["available"] is False
    assert info["version"] == "1.0.0"
    assert info["asset_name"] == "DynamicIsland-1.0.0-setup.exe"

    info = check_answer("v1.0.0", ())
    assert info["available"] is False

    info = check_answer("v1.2.3-beta", ("DynamicIsland-1.2.3-beta-setup.exe",),
                        current="1.2.3")
    assert info["available"] is False


def check_unavailable() -> None:
    def not_found(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    updater._api_json = not_found
    assert updater.latest_release() is None
    info = updater.check("1.0.0")
    assert info["available"] is False
    assert info["version"] == ""
    assert info["asset_url"] is None
    assert info["error"] == "not_found", info
    assert info["code"] == "not_found" and info["status"] == 404, info
    assert info["url"] == updater.RELEASES_URL

    def forbidden(url):
        raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)

    updater._api_json = forbidden
    assert updater.check("1.0.0")["code"] == "rate_limited"
    assert updater.check("1.0.0")["status"] == 403
    updater._BACKOFF_UNTIL = float("inf")
    backoff = updater.check("1.0.0", use_backoff=True)
    assert backoff["code"] == "rate_limited" and backoff["status"] == 403
    updater._BACKOFF_UNTIL = 0.0

    def offline(url):
        raise urllib.error.URLError("offline")

    updater._api_json = offline
    assert updater.latest_release() is None
    info = updater.check()
    assert info["error"] == "offline" and info["code"] == "offline", info
    assert info["status"] is None

    def bad_json(url):
        raise ValueError("expecting value")

    updater._api_json = bad_json
    assert updater.latest_release() is None
    assert updater.check()["code"] == "invalid"


def check_download() -> None:
    payload = b"x" * 700_000
    info = _info(payload, "../../evil name setup.exe")
    response = _FakeResponse(payload, {
        "Content-Length": str(len(payload)),
        "Content-Type": "application/octet-stream",
    })
    timeouts: list[int] = []

    def fake_open(url, timeout):
        timeouts.append(timeout)
        return response

    updater._urlopen = fake_open
    with tempfile.TemporaryDirectory() as tmp:
        path = updater.download(info, tmp)
        assert path is not None
        assert path.parent.parent == Path(tmp), path
        assert path.name == "evil_name_setup.exe", path.name
        assert path.read_bytes() == payload
        assert not list(Path(tmp).rglob("*.part"))
        assert timeouts == [updater.READ_TIMEOUT], timeouts
        assert response.read_sizes and max(response.read_sizes) <= updater.CHUNK

    with tempfile.TemporaryDirectory() as tmp:
        def huge_open(url, timeout):
            return _FakeResponse(b"", {"Content-Length": str(updater.MAX_BYTES + 1)})

        updater._urlopen = huge_open
        assert updater.download(info, tmp) is None
        assert not list(Path(tmp).iterdir()), list(Path(tmp).iterdir())

    with tempfile.TemporaryDirectory() as tmp:
        def broken_open(url, timeout):
            return _FakeResponse(payload, {
                "Content-Length": str(len(payload)),
                "Content-Type": "application/octet-stream",
            }, fail_after=1)

        updater._urlopen = broken_open
        assert updater.download(info, tmp) is None
        assert not list(Path(tmp).iterdir()), list(Path(tmp).iterdir())

    calls: list[str] = []

    def must_not_call(url, timeout):
        calls.append(url)
        raise AssertionError("download called without an asset")

    updater._urlopen = must_not_call
    assert updater.download({"asset_url": None, "asset_name": "x.exe"}, ".") is None
    assert calls == []

    msi_payload = b"msi-bytes"
    msi = _info(msi_payload, "DynamicIsland-1.2.3-install.msi")
    updater._urlopen = lambda url, timeout: _FakeResponse(msi_payload, {
        "Content-Length": str(len(msi_payload)),
        "Content-Type": "application/x-msi",
    })
    with tempfile.TemporaryDirectory() as tmp:
        path = updater.download(msi, tmp)
        assert path is not None and path.name == "DynamicIsland-1.2.3-install.msi"

    updater._urlopen = lambda url, timeout: _FakeResponse(payload, {
        "Content-Length": str(len(payload)),
        "Content-Type": "text/html",
    })
    with tempfile.TemporaryDirectory() as tmp:
        assert updater.download(info, tmp) is None, "HTML error page accepted"


def check_download_trust() -> None:
    payload = b"PE-installer"
    good = _info(payload)
    response = _FakeResponse(payload, {
        "Content-Length": str(len(payload)),
        "Content-Type": "application/octet-stream",
    })
    calls: list[str] = []

    def fake_open(url, timeout):
        calls.append(url)
        return response

    bad_urls = (
        "http://github.com/Lore11-P/dynamic-island-windows/releases/download/v9/x.exe",
        "https://evil.test/x-setup.exe",
        "https://user:pass@github.com/x-setup.exe",
        "https://github.com.evil.test/x-setup.exe",
    )
    updater._urlopen = fake_open
    with tempfile.TemporaryDirectory() as tmp:
        for url in bad_urls:
            bad = dict(good, asset_url=url)
            assert updater.download(bad, tmp) is None, url
        assert calls == [], calls
        assert not list(Path(tmp).iterdir())

    redirect = _FakeResponse(payload, {
        "Content-Length": str(len(payload)),
        "Content-Type": "application/octet-stream",
    }, url="https://evil.test/x-setup.exe")
    updater._urlopen = lambda url, timeout: redirect
    with tempfile.TemporaryDirectory() as tmp:
        assert updater.download(good, tmp) is None, "untrusted redirect accepted"
        assert not list(Path(tmp).iterdir())

    trunc = _FakeResponse(payload, {
        "Content-Length": "100",
        "Content-Type": "application/octet-stream",
    })
    updater._urlopen = lambda url, timeout: trunc
    with tempfile.TemporaryDirectory() as tmp:
        assert updater.download(dict(good, size=100), tmp) is None

    wrong = _FakeResponse(payload, {
        "Content-Length": str(len(payload)),
        "Content-Type": "application/octet-stream",
    })
    updater._urlopen = lambda url, timeout: wrong
    with tempfile.TemporaryDirectory() as tmp:
        bad = dict(good, asset_digest="sha256:" + "b" * 64)
        assert updater.download(bad, tmp) is None, "wrong digest accepted"
        no_digest = dict(good)
        no_digest.pop("asset_digest")
        assert updater.download(no_digest, tmp) is None, "missing digest accepted"

    assert updater._trusted_url(GH)
    assert updater._trusted_url(OBJECT)
    assert not updater._trusted_url("https://github.com:8443/x")


def check_filename() -> None:
    name = updater._safe_name("D" * 140 + "-setup.exe")
    assert name.lower().endswith(".exe"), name
    assert len(name) <= 120, len(name)
    assert updater._safe_name("../../evil name setup.exe") == "evil_name_setup.exe"
    msi = updater._safe_name("D" * 140 + "-install.msi")
    assert msi.lower().endswith(".msi") and len(msi) <= 120, msi


def check_async_delivery() -> None:
    """check_async must deliver on the thread that owns the QApplication."""
    try:
        from PySide6.QtCore import QEventLoop, QTimer
        from PySide6.QtWidgets import QApplication
    except Exception as exc:  # pragma: no cover - PySide6 is a hard dependency
        print(f"async delivery skipped: {exc}")
        return

    app = QApplication.instance() or QApplication([])  # noqa: F841
    updater._api_json = lambda url: _release(
        "v1.2.3", ("DynamicIsland-1.2.3-setup.exe",))
    loop = QEventLoop()
    seen: dict = {}

    def done(info):
        seen["thread"] = threading.current_thread().ident
        seen["info"] = info
        loop.quit()

    updater.check_async(done)
    QTimer.singleShot(2000, loop.quit)
    loop.exec()
    assert seen.get("thread") == threading.main_thread().ident, \
        "check_async callback not on the GUI thread"
    assert seen.get("info", {}).get("available") is True, seen
    assert not updater._PENDING, updater._PENDING


def check_paths() -> None:
    assert config.resource_path().resolve() == config.ROOT.resolve()
    assert config.resource_path("dynamic_island", "app.py").is_file()
    assert config.resource_path("LICENSE").is_file()

    packaging = ROOT / "packaging"
    for name in ("dynamic_island.spec", "installer.iss", "build.ps1", "README.md"):
        assert (packaging / name).is_file(), name
    spec = (packaging / "dynamic_island.spec").read_text(encoding="utf-8")
    for token in ("dynamic_island/assets", "extension", "scripts", "pathex",
                  "upx=False", "DynamicIsland"):
        assert token in spec, token
    iss = (packaging / "installer.iss").read_text(encoding="utf-8")
    for token in ("PrivilegesRequired=lowest",
                  "DynamicIsland-{#MyAppVersion}-setup",
                  "{localappdata}\\Programs\\Dynamic Island",
                  "compiler:Languages\\Italian.isl"):
        assert token in iss, token
    build = (packaging / "build.ps1").read_text(encoding="utf-8")
    for token in ("-SkipBuild", "-SkipInstaller", "pyinstaller", "ISCC.exe"):
        assert token in build, token


def main() -> int:
    real_api = updater._api_json
    real_urlopen = updater._urlopen
    try:
        check_constants()
        check_versions()
        check_release_parsing()
        check_assets()
        check_unavailable()
        check_download()
        check_download_trust()
        check_filename()
        check_async_delivery()
        check_paths()
    finally:
        updater._api_json = real_api
        updater._urlopen = real_urlopen
    print("updater check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
