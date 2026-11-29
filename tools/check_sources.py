"""Self-check for the multi-source work map, with synthetic Claude/Codex/Cursor data."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island.providers import workmap  # noqa: E402


def iso(delta_minutes: int) -> str:
    stamp = datetime.now(timezone.utc) - timedelta(minutes=delta_minutes)
    return stamp.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def write_claude(root: Path) -> Path:
    path = root / "projects" / "C--progetto" / "sessione.jsonl"
    path.parent.mkdir(parents=True)
    records = [
        {"type": "user", "isSidechain": False, "timestamp": iso(6),
         "cwd": "C:/progetto", "message": {"role": "user", "content": "Analizza il progetto"}},
        {"type": "assistant", "isSidechain": False, "timestamp": iso(5),
         "cwd": "C:/progetto", "message": {
             "role": "assistant", "model": "claude-opus-4-5-20251101",
             "content": [
                 {"type": "tool_use", "id": "t1", "name": "Read",
                  "input": {"file_path": "C:/progetto/src/a.py"}},
                 {"type": "tool_use", "id": "t2", "name": "Bash",
                  "input": {"command": "npm install"}},
             ],
             "usage": {"input_tokens": 1000, "cache_read_input_tokens": 50000,
                       "cache_creation_input_tokens": 0, "output_tokens": 200},
         }},
        {"type": "user", "isSidechain": False, "timestamp": iso(4),
         "cwd": "C:/progetto", "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": "t1", "is_error": False},
             {"type": "tool_result", "tool_use_id": "t2", "is_error": True},
         ]}},
        {"type": "assistant", "isSidechain": False, "timestamp": iso(3),
         "cwd": "C:/progetto", "message": {
             "role": "assistant", "model": "claude-opus-4-5-20251101",
             "content": [{"type": "text", "text": "Fatto"}],
         }},
    ]
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n",
                    encoding="utf-8")
    return path


def write_codex(root: Path) -> Path:
    path = root / "sessions" / "2026" / "rollout.jsonl"
    path.parent.mkdir(parents=True)
    records = [
        {"type": "session_meta", "timestamp": iso(9),
         "payload": {"cwd": "C:/progetto", "model": "gpt-5-codex", "id": "cx1"}},
        {"type": "event_msg", "timestamp": iso(8),
         "payload": {"type": "user_message", "message": "Sistema il bug"}},
        {"type": "response_item", "timestamp": iso(7),
         "payload": {"type": "function_call", "name": "shell", "call_id": "c1",
                     "arguments": json.dumps({"command": ["npm", "test"]})}},
        {"type": "response_item", "timestamp": iso(6),
         "payload": {"type": "function_call_output", "call_id": "c1",
                     "output": json.dumps({"success": True})}},
        {"type": "response_item", "timestamp": iso(5),
         "payload": {"type": "function_call", "name": "spawn_agent", "call_id": "c2",
                     "arguments": json.dumps({"description": "Review del modulo"})}},
        {"type": "response_item", "timestamp": iso(4),
         "payload": {"type": "function_call_output", "call_id": "c2",
                     "output": json.dumps({"success": True})}},
        {"type": "event_msg", "timestamp": iso(3),
         "payload": {"type": "token_count", "info": {
             "last_token_usage": {"input_tokens": 1200, "cached_input_tokens": 30000,
                                  "output_tokens": 300, "total_tokens": 31500},
             "model_context_window": 258400}}},
        {"type": "response_item", "timestamp": iso(2),
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "Fatto"}]}},
    ]
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n",
                    encoding="utf-8")
    return path


def write_cursor(root: Path) -> Path:
    path = root / "User" / "globalStorage" / "state.vscdb"
    path.parent.mkdir(parents=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE composerHeaders (composerId TEXT PRIMARY KEY, workspaceId TEXT, "
                "createdAt INTEGER, lastUpdatedAt INTEGER, isArchived INTEGER, isSubagent INTEGER, "
                "recency INTEGER, checkpointAt INTEGER, subagentTypeName TEXT, value TEXT)")
    con.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value TEXT)")
    now = int(datetime.now(timezone.utc).timestamp() * 1000)
    composer = {
        "composerId": "c1", "createdAt": now - 60000,
        "fullConversationHeadersOnly": [{"bubbleId": "b1"}, {"bubbleId": "b2"}],
        "conversationMap": {},
        "modelConfig": {"modelName": "claude-sonnet-4-5"},
    }
    bubbles = {
        "b1": {"type": 1, "text": "Crea una pagina", "createdAt": now - 50000},
        "b2": {"type": 2, "text": "", "createdAt": now - 40000,
               "tokenCount": 12000,
               "toolFormerData": {"name": "edit_file",
                                  "params": json.dumps({"target_file": "src/app.tsx"}),
                                  "status": "completed"}},
    }
    con.execute("INSERT INTO composerHeaders VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("c1", "C:/progetto", now - 60000, now - 40000, 0, 0, now, None, "",
                 json.dumps({"isDraft": False})))
    con.execute("INSERT INTO cursorDiskKV VALUES (?,?)",
                ("composerData:c1", json.dumps(composer)))
    for bubble_id, bubble in bubbles.items():
        con.execute("INSERT INTO cursorDiskKV VALUES (?,?)",
                    (f"bubbleId:c1:{bubble_id}", json.dumps(bubble)))
    con.commit()
    con.close()
    return path


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        write_claude(base / "claude")
        write_codex(base / "codex")
        write_cursor(base / "cursor")
        workmap.CLAUDE_HOME = base / "claude"
        workmap.CODEX_HOME = base / "codex"
        workmap.CURSOR_HOME = base / "cursor"
        workmap.CURSOR_DB = base / "cursor" / "User" / "globalStorage" / "state.vscdb"
        workmap.DB_PATH = str(base / "missing-opencode.db")
        workmap._CLAUDE_META.clear()
        workmap._CODEX_META.clear()
        workmap._MAP_CACHE.clear()

        snap = workmap.snapshot("")
        sources = {item["source"] for item in snap["sessions"]}
        assert sources == {"claude", "codex", "cursor"}, sources
        print("sessions ok", sorted(sources))

        by_source = {item["source"]: item for item in snap["sessions"]}
        claude = workmap.snapshot(by_source["claude"]["id"])
        stations = {s["id"]: s["count"] for s in claude["map"]["stations"]}
        assert stations["you"] == 1 and stations["model"] == 2, stations
        assert stations["files"] == 1 and stations["web"] == 1, stations
        assert claude["map"]["errors"] == 1, claude["map"]["errors"]
        assert claude["map"]["context"]["tokens"] == 51200, claude["map"]["context"]
        print("claude map ok")

        codex = workmap.snapshot(by_source["codex"]["id"])
        stations = {s["id"]: s["count"] for s in codex["map"]["stations"]}
        assert stations["you"] == 1 and stations["model"] == 1, stations
        assert stations["web"] == 1 and stations["agents"] == 1, stations
        assert codex["map"]["context"]["limit"] == 258400, codex["map"]["context"]
        assert codex["map"]["subagents"][0]["title"] == "Review del modulo"
        print("codex map ok")

        cursor = workmap.snapshot(by_source["cursor"]["id"])
        stations = {s["id"]: s["count"] for s in cursor["map"]["stations"]}
        assert stations["you"] == 1 and stations["model"] == 1, stations
        assert stations["files"] == 1, stations
        assert cursor["map"]["context"]["tokens"] == 12000, cursor["map"]["context"]
        print("cursor map ok")
    print("source check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
