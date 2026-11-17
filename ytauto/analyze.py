"""Ask OpenAI to read the transcript and return title parts, playlists, chapters and key points."""
from __future__ import annotations

import json
import logging
import os

from .formatting import transcript_for_prompt

log = logging.getLogger("ytauto")

SYSTEM_PROMPT = """You help maintain a YouTube channel of recorded spiritual classes: lectures on Vaishnava \
scriptures such as Srimad Bhagavatam (SB), Bhagavad Gita (BG) and Caitanya Caritamrta (CC). Each recording is a \
live stream that usually starts with kirtan (devotional chanting and music), then opening prayers, then the verse \
is recited and the class (lecture) follows, sometimes ending with questions and answers or more kirtan.

The transcript is machine generated, so Sanskrit words and names are often misspelled. Work out:
- verse: the verse reference in the channel's style, e.g. "SB 1.2.1", "BG 2.13", "CC Madhya 20.108". It is usually \
announced aloud ("Canto 1, Chapter 2, Text 1"). null if the class is not on a specific verse.
- verse_confidence: "high" only if the reference is clearly announced in the transcript; "low" if you are inferring it.
- topic: a short topic for the title (2 to 6 words), matching the style and casing of the example titles.
- location: the city or place ONLY if it appears in the existing stream title or description. Never guess it from \
the transcript. null otherwise.
- timezone: the IANA time zone of that location (e.g. "America/Chicago", "Asia/Kolkata"). null if location is null.
- playlists: which of the channel's existing playlists this class belongs in, using the exact names from the list. \
Use the sample titles to see how each playlist is organised (by scripture, canto, chapter, place, year, festival or \
series). Choose only playlists that clearly fit, at most the number given. Empty list if none fit.
- lecture_start_seconds: when the kirtan ends and the class begins (start of the opening prayers or verse recitation).
- lecture_end_seconds: when the class ends (before any closing kirtan, or the end of the video).
- chapters: 5 to 12 chapters in time order. If the video starts with kirtan, the first is at 0 seconds titled \
"Kirtan". One chapter must start at lecture_start_seconds. Chapter titles are short (under 60 characters) and \
describe what is discussed.
- key_points: 3 to 5 one-sentence key points from the class.
- notes: anything a human should double check (unclear verse number, no fitting playlist, ...). Empty string if none.

All times are in whole seconds from the start of the video and must be within the video's duration."""


def _schema(playlist_names: list[str]) -> dict:
    playlist_item = {"type": "string"}
    if 0 < len(playlist_names) <= 250:  # OpenAI's enum size limit; larger lists are checked after the call
        playlist_item["enum"] = playlist_names
    props = {
        "verse": {"type": ["string", "null"]},
        "verse_confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "topic": {"type": "string"},
        "location": {"type": ["string", "null"]},
        "timezone": {"type": ["string", "null"]},
        "playlists": {"type": "array", "items": playlist_item},
        "lecture_start_seconds": {"type": "integer"},
        "lecture_end_seconds": {"type": "integer"},
        "chapters": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"start_seconds": {"type": "integer"}, "title": {"type": "string"}},
                "required": ["start_seconds", "title"],
            },
        },
        "key_points": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
    }
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


def analyze(
    cfg: dict, segments: list[dict], *, title: str, description: str, stream_date: str, duration: int,
    playlist_names: list[str], playlists_text: str,
) -> dict:
    from openai import OpenAI

    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("Set OPENAI_API_KEY in the .env file.")
    examples = "\n".join(f"- {e}" for e in cfg["title"]["examples"]) or "(none given)"
    user_prompt = f"""Example titles from this channel:
{examples}

Playlists on the channel (choose at most {cfg["playlist_choice"]["max_per_video"]}):
{playlists_text}

Existing stream title: {title}
Existing stream description:
{(description or "")[:1500] or "(empty)"}

Stream date (approximate): {stream_date}
Video duration: {duration} seconds

Transcript (each line starts with its time in seconds from the start of the video):
{transcript_for_prompt(segments)}"""

    resp = OpenAI().chat.completions.create(
        model=cfg["openai"]["model"],
        messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "class_analysis", "strict": True, "schema": _schema(playlist_names)},
        },
    )
    msg = resp.choices[0].message
    if getattr(msg, "refusal", None):
        raise RuntimeError(f"OpenAI refused: {msg.refusal}")
    if resp.usage:
        log.info("OpenAI tokens: %d in, %d out", resp.usage.prompt_tokens, resp.usage.completion_tokens)
    return json.loads(msg.content)
