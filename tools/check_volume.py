"""Self-check for VolumeProvider with a fake endpoint (real volume untouched)."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.providers.volume import VolumeProvider  # noqa: E402


class FakeEndpoint:
    def __init__(self, level: float = 0.56, muted: bool = False):
        self.level = level
        self.muted = muted
        self.sets: list[float] = []

    def GetMasterVolumeLevelScalar(self) -> float:
        return self.level

    def GetMute(self) -> bool:
        return self.muted

    def SetMasterVolumeLevelScalar(self, value, _context) -> None:
        self.level = value
        self.sets.append(value)


def main() -> int:
    endpoint = FakeEndpoint()
    seen: list = []
    provider = VolumeProvider({}, endpoint=endpoint)
    provider.updated.connect(seen.append)
    assert provider.available is True
    assert provider.brightness() is None
    assert provider.brightness_supported is False

    provider._poll()
    assert seen[-1]["level"] == 56 and seen[-1]["muted"] is False
    provider._poll()
    assert len(seen) == 1, "unchanged volume must not emit"
    print("read and change-only emit ok")

    assert provider.set_level(70) is True
    assert endpoint.sets == [0.7]
    provider._poll()
    assert len(seen) == 1, "echo of set_level must be suppressed"
    provider._poll()
    assert len(seen) == 1
    print("echo suppression ok")

    endpoint.muted = True
    provider._poll()
    assert seen[-1]["muted"] is True and len(seen) == 2
    print("mute change ok")

    assert provider.set_level(-10) is True
    assert endpoint.level == 0.0
    assert provider.set_level(150) is True
    assert endpoint.level == 1.0
    assert provider.set_level("bad") is False
    print("clamping ok")

    with patch("dynamic_island.providers.volume._open_endpoint", return_value=None):
        missing = VolumeProvider({})
    assert missing.available is False
    assert missing.set_level(50) is False
    missing.start()
    missing._poll()
    missing.stop()
    assert missing.brightness() is None
    print("unavailable fallback ok")

    provider.start()
    provider.stop()
    print("volume check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
