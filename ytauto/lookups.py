"""Cached lookups: the channel's playlists, and location -> timezone."""
from __future__ import annotations

import json
import logging
import time
from zoneinfo import ZoneInfo

from .config import DATA

log = logging.getLogger("ytauto")


def valid_timezone(name: str | None) -> bool:
    if not name:
        return False
    try:
        ZoneInfo(name)
        return True
    except Exception:
        return False


class PlaylistCatalog:
    """The channel's playlists with a few sample video titles each, so the AI can see how they're organised.
    Cached in data/playlists.json and refreshed every few hours (each refresh costs ~1 API unit per playlist)."""

    def __init__(self, yt, cfg: dict):
        self.yt = yt
        self.cfg = cfg["playlist_choice"]
        self.path = DATA / "playlists.json"
        self._items: list[dict] | None = None

    def items(self) -> list[dict]:
        if self._items is not None:
            return self._items
        max_age = float(self.cfg["refresh_hours"]) * 3600
        if self.path.exists():
            cached = json.loads(self.path.read_text())
            if time.time() - cached.get("fetched_at", 0) < max_age:
                self._items = cached["playlists"]
                return self._items
        log.info("Refreshing the channel's playlist list")
        exclude = {e.strip().lower() for e in self.cfg["exclude"]}
        items = [p for p in self.yt.playlists() if p["title"].strip().lower() not in exclude]
        for p in items:
            p["samples"] = self.yt.playlist_sample_titles(p["id"]) if p["count"] else []
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"fetched_at": time.time(), "playlists": items}, indent=2, ensure_ascii=False))
        self._items = items
        return items

    def ids_by_title(self) -> dict[str, str]:
        return {p["title"]: p["id"] for p in self.items()}

    def for_prompt(self) -> str:
        lines = []
        for p in self.items():
            line = f'- "{p["title"]}" ({p["count"]} videos)'
            if p.get("description"):
                line += f' about: {p["description"][:150].replace(chr(10), " ")}'
            if p.get("samples"):
                line += " | e.g. " + "; ".join(p["samples"][:5])
            lines.append(line)
        return "\n".join(lines) or "(the channel has no playlists)"


class Timezones:
    """Location -> IANA timezone. Order: config `locations`, cache, then a tiny OpenAI lookup (cached)."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.default = cfg["default_timezone"]
        self.manual = {str(k).strip().lower(): v for k, v in cfg["locations"].items()}
        self.path = DATA / "timezones.json"
        self.cache: dict[str, str] = json.loads(self.path.read_text()) if self.path.exists() else {}

    def remember(self, location: str | None, tz: str | None) -> None:
        if location and valid_timezone(tz):
            key = location.strip().lower()
            if self.cache.get(key) != tz:
                self.cache[key] = tz
                self._save()

    def for_location(self, location: str | None) -> str:
        if not location:
            return self.default
        key = location.strip().lower()
        for source in (self.manual, self.cache):
            if valid_timezone(source.get(key)):
                return source[key]
        tz = self._ask_openai(location)
        if valid_timezone(tz):
            self.remember(location, tz)
            return tz
        log.warning("Could not find a timezone for %r; using %s. Add it under `locations` in config.yaml.",
                    location, self.default)
        return self.default

    def _ask_openai(self, location: str) -> str | None:
        from openai import OpenAI

        try:
            resp = OpenAI().chat.completions.create(
                model=self.cfg["openai"]["model"],
                messages=[{"role": "user", "content": f"IANA time zone name for this place: {location!r}. "
                                                      "Use null if you can't tell where it is."}],
                response_format={"type": "json_schema", "json_schema": {"name": "tz", "strict": True, "schema": {
                    "type": "object", "additionalProperties": False, "required": ["timezone"],
                    "properties": {"timezone": {"type": ["string", "null"]}},
                }}},
            )
            return json.loads(resp.choices[0].message.content)["timezone"]
        except Exception:
            log.exception("Timezone lookup failed for %r", location)
            return None

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.cache, indent=2, ensure_ascii=False))
