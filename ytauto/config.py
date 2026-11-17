"""Loads config.yaml (settings) and .env (secrets)."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

DEFAULTS = {
    "start_date": None,
    "default_timezone": "America/Chicago",
    "locations": {},
    "title": {
        "with_location": "{verse} {topic}, {location}, {date}",
        "without_location": "{verse} {topic}, {date}",
        "no_verse_with_location": "{topic}, {location}, {date}",
        "no_verse_without_location": "{topic}, {date}",
        "date_format": "%b %-d %Y",
        "examples": [],
    },
    "playlist_choice": {"max_per_video": 2, "exclude": [], "refresh_hours": 12},
    "description": {"header": "", "footer": "", "keep_original": False},
    "transcription": {
        "backend": "local",
        "local_model": "large-v3-turbo",
        "language": "en",
        "cookies_from_browser": "",
    },
    "openai": {"model": "gpt-5-mini"},
    "google_sheet_id": "",
    "min_minutes_after_end": 30,
    "max_attempts": 3,
}


def _merge(base: dict, override: dict | None) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: Path | None = None) -> dict:
    load_dotenv(ROOT / ".env")
    path = Path(path) if path else ROOT / "config.yaml"
    if not path.exists():
        raise SystemExit(f"Missing {path}. Copy config.example.yaml to config.yaml and fill it in.")
    with open(path, encoding="utf-8") as f:
        cfg = _merge(DEFAULTS, yaml.safe_load(f))
    if not cfg["start_date"]:
        raise SystemExit("Set start_date in config.yaml (only streams from that date on are processed).")
    cfg["start_date"] = str(cfg["start_date"])
    cfg["locations"] = cfg["locations"] or {}
    cfg["playlist_choice"]["exclude"] = cfg["playlist_choice"].get("exclude") or []
    cfg["title"]["examples"] = cfg["title"].get("examples") or []
    return cfg
