from __future__ import annotations

import json
import os
from pathlib import Path

from . import platform

APP_NAME = "Dynamic Island"
APP_ID = "DynamicIsland"

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"

DATA_DIR = platform.config_dir()
CONFIG_PATH = DATA_DIR / "config.json"
LOG_PATH = DATA_DIR / "island.log"

DEFAULT_CONFIG = {
    "top_offset": 10,
    "hide_fullscreen": True,
    "show_agents": True,
    "show_external_agents": True,
    "show_workmap": True,
    "workmap_session": "",
    "workmap_poll_ms": 1500,
    "show_downloads": True,
    "show_steam": True,
    "show_bluetooth": True,
    "show_opencode": True,
    "show_system": True,
    "show_processes": True,
    "show_weather": True,
    "weather_city": "",
    "weather_lat": None,
    "weather_lon": None,
    "weather_poll_ms": 600000,
    "processes_poll_ms": 2500,
    "processes_gpu_poll_ms": 8000,
    "max_process_rows": 10,
    "external_poll_ms": 3000,
    "max_bluetooth_rows": 2,
    "media_poll_ms": 700,
    "downloads_poll_ms": 1000,
    "steam_poll_ms": 2000,
    "agents_poll_ms": 2500,
    "hover_expand_ms": 160,
    "hover_collapse_ms": 480,
    "notification_ms": 3000,
    "max_download_rows": 2,
    "max_agent_rows": 2,
    "max_file_rows": 4,
    "max_files": 20,
    "auto_hide_ms": 60000,
    "autostart": True,
    "focus_mode": False,
    "hotzone_px": 10,
    "hotzone_half_width": 300,
    "peek_ms": 3000,
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        if isinstance(raw, dict):
            cfg.update({k: v for k, v in raw.items() if k in DEFAULT_CONFIG})
    except Exception:
        pass
    return cfg


def save_config(cfg: dict) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


def ensure_data_dir() -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass

