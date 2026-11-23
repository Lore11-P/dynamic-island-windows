"""Self-check for the work map provider. Run with the project venv."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.providers import workmap  # noqa: E402


def main() -> int:
    cases = [
        ("read", {"filePath": "C:/a/b/c.py"}, "files"),
        ("write", {"filePath": "x/y.md"}, "files"),
        ("shell", {"command": "Get-ChildItem -Recurse"}, "files"),
        ("shell", {"command": "npm install foo"}, "web"),
        ("shell", {"command": "git push"}, "web"),
        ("shell", {"command": "python build.py"}, "shell"),
        ("webfetch", {"url": "https://www.github.com/x"}, "web"),
        ("task", {"description": "Modulo honeypot"}, "agents"),
        ("skill", {"name": "browser"}, "skills"),
        ("todowrite", {}, "you"),
        ("blender_execute_blender_code", {}, "web"),
        ("Read", {"file_path": "C:/a/b/c.py"}, "files"),
        ("run_terminal_command", {"command": "npm install"}, "web"),
        ("apply_patch", {"input": "*** Begin Patch"}, "files"),
        ("update_plan", {}, "you"),
        ("spawn_agent", {"description": "Modulo"}, "agents"),
        ("web_search", {"query": "x"}, "web"),
        ("askuserquestion", {}, "you"),
        ("edit_file", {"target_file": "src/app.tsx"}, "files"),
    ]
    for name, tool_input, want in cases:
        got, _label = workmap.classify(name, tool_input)
        assert got == want, f"{name}: {got} != {want}"
    assert workmap._tail_path(r"C:\a\b\c.py") == "b/c.py"
    assert workmap._host("https://www.example.com/x?q=1") == "example.com"

    if not os.path.exists(workmap.DB_PATH):
        print("workmap check ok (no database)")
        return 0

    snap = workmap.snapshot("")
    assert isinstance(snap, dict)
    assert isinstance(snap.get("sessions"), list)
    assert snap.get("selected") in ("",) + tuple(s["id"] for s in snap["sessions"])
    board = snap.get("map")
    if board:
        assert len(board["stations"]) == len(workmap.STATIONS)
        assert {s["id"] for s in board["stations"]} == workmap.STATION_IDS
        assert len(board["route"]) <= 6
        assert all(e["station"] in workmap.STATION_IDS for e in board["entries"])
        pct = board["context"]["percent"]
        assert pct is None or 0.0 <= pct <= 100.0
        for item in board["feed"]:
            assert "\n" not in (item.get("label") or "")
        print("workmap check ok:", board["session"]["title"],
              board["context"]["percent"], len(board["feed"]))
    else:
        print("workmap check ok (no sessions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
