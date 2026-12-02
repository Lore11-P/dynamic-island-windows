"""Self-check for PowerProvider with a mocked psutil battery."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.providers.power import PowerProvider  # noqa: E402

TARGET = "dynamic_island.providers.power.psutil.sensors_battery"


def battery(percent, plugged, secsleft):
    return SimpleNamespace(
        percent=percent, power_plugged=plugged, secsleft=secsleft)


def main() -> int:
    seen: list = []
    provider = PowerProvider({})
    provider.updated.connect(seen.append)

    with patch(TARGET, return_value=battery(78.6, True, -2)):
        provider._poll()
    assert seen[-1]["percent"] == 79
    assert seen[-1]["plugged"] is True and seen[-1]["charging"] is True
    assert seen[-1]["secsleft"] is None
    assert seen[-1]["at"] > 0
    print("charging ok")

    with patch(TARGET, return_value=battery(45, False, 3600)):
        provider._poll()
    assert seen[-1]["percent"] == 45
    assert seen[-1]["plugged"] is False and seen[-1]["charging"] is False
    assert seen[-1]["secsleft"] == 3600
    print("discharging ok")

    with patch(TARGET, return_value=battery(150, True, -1)):
        provider._poll()
    assert seen[-1]["percent"] == 100
    with patch(TARGET, return_value=battery(-5, False, 0)):
        provider._poll()
    assert seen[-1]["percent"] == 0
    print("clamping ok")

    count = len(seen)
    with patch(TARGET, return_value=battery(12, True, 7200)):
        provider._poll()
        provider._poll()
    assert len(seen) == count + 1, "duplicate state must not emit"
    print("change-only emit ok")

    with patch(TARGET, return_value=None):
        provider._poll()
    assert seen[-1] is None and provider.payload() is None
    count = len(seen)
    with patch(TARGET, return_value=None):
        provider._poll()
    assert len(seen) == count, "no-battery state must be stable"
    print("no battery ok")

    provider.start()
    provider.stop()
    assert provider._thread is not None
    print("power check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
