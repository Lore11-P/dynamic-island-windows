"""Self-check for the process/weather providers and their Kubai assets."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.providers.processes import ProcessesProvider  # noqa: E402
from dynamic_island.providers.weather import DESCRIPTIONS, _icon  # noqa: E402


def main() -> int:
    rows = [
        {"pid": i, "name": f"p{i}", "cpu": i, "ram": 100 - i,
         "gpu": 0, "gpu_mem": 0, "net": i % 7}
        for i in range(1, 31)
    ]
    rows[4].update({"gpu": 90, "gpu_mem": 2_000_000_000})
    selected = {row["pid"]: row for row in ProcessesProvider._select(rows)}
    assert len(selected) <= 48
    assert max(item["cpu"] for item in selected.values()) == 30
    assert max(item["ram"] for item in selected.values()) == 99
    assert max(item["gpu"] for item in selected.values()) == 90
    assert max(item["net"] for item in selected.values()) == 6
    print("process selection ok", len(selected))

    assert _icon(0, True) == "sun" and _icon(0, False) == "moon"
    assert _icon(2, True) == "cloud-sun" and _icon(2, False) == "cloud-moon"
    assert _icon(65, True) == "cloud-rain"
    assert _icon(75, True) == "cloud-snow"
    assert _icon(95, True) == "cloud-lightning"
    assert all(code in DESCRIPTIONS for code in (0, 2, 65, 75, 95))
    print("weather mapping ok")

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication
    from dynamic_island import icons

    app = QGuiApplication.instance() or QGuiApplication([])
    names = ("sun", "moon", "cloud-sun", "cloud-moon", "cloud", "cloud-rain",
             "cloud-snow", "cloud-lightning", "cloud-fog", "cpu")
    assert all(icons.kubai(name) is not None for name in names)
    del app
    print("kubai assets ok", len(names))
    print("process check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
