"""Pure text helpers: titles, chapters, descriptions. No network calls here."""
from __future__ import annotations

import re

TITLE_MAX = 100            # YouTube title limit (characters)
DESCRIPTION_MAX = 5000     # YouTube description limit (bytes)


def sanitize(text: str) -> str:
    """YouTube rejects < and > in titles and descriptions."""
    return (text or "").replace("<", "").replace(">", "")


def one_line(text: str) -> str:
    return re.sub(r"\s+", " ", sanitize(text)).strip()


def format_ts(seconds: float) -> str:
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_duration(iso: str | None) -> int:
    """ISO 8601 duration from the YouTube API (e.g. PT1H32M10S) -> seconds."""
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def build_title(title_cfg: dict, verse: str | None, topic: str, location: str | None, date_str: str) -> str:
    key = ("" if verse else "no_verse_") + ("with_location" if location else "without_location")
    template = title_cfg[key]

    def render(t: str) -> str:
        return one_line(template.format(verse=verse or "", topic=t, location=location or "", date=date_str))

    topic = one_line(topic)
    title = render(topic)
    if len(title) > TITLE_MAX:
        overflow = len(title) - TITLE_MAX
        topic = topic[: max(0, len(topic) - overflow - 1)].rstrip() + "…"
        title = render(topic)
    return title[:TITLE_MAX]


def clean_chapters(chapters: list[dict], duration: int) -> list[tuple[int, str]]:
    """Apply YouTube's chapter rules: start at 0:00, ascending, >=10s each, at least 3.
    Returns [] if the rules can't be met (the description then has no chapter list)."""
    items = sorted(
        (int(c.get("start_seconds", 0)), one_line(c.get("title", "")))
        for c in chapters or []
        if one_line(c.get("title", ""))
    )
    if duration:
        items = [(s, t) for s, t in items if 0 <= s <= duration - 10]
    if not items:
        return []
    if items[0][0] != 0:
        if items[0][0] < 10:
            items[0] = (0, items[0][1])
        else:
            items.insert(0, (0, "Kirtan"))
    out: list[tuple[int, str]] = []
    for start, title in items:
        if out and start - out[-1][0] < 10:
            continue
        out.append((start, title[:100]))
    return out if len(out) >= 3 else []


def build_description(
    *,
    title: str,
    chapters: list[tuple[int, str]],
    key_points: list[str],
    header: str = "",
    footer: str = "",
    original: str = "",
) -> str:
    chapter_block = "Chapters\n" + "\n".join(f"{format_ts(s)} {t}" for s, t in chapters) if chapters else ""
    points = [one_line(p) for p in key_points or [] if one_line(p)]
    points_block = "Key points\n" + "\n".join(f"• {p}" for p in points) if points else ""

    def assemble(parts: list[str]) -> str:
        return "\n\n".join(sanitize(p).strip() for p in parts if p and p.strip())

    # Drop the least important parts first until it fits YouTube's limit.
    candidates = [
        [title, header, chapter_block, points_block, footer, original],
        [title, header, chapter_block, points_block, footer],
        [title, header, chapter_block, footer],
        [title, chapter_block],
    ]
    for parts in candidates:
        text = assemble(parts)
        if len(text.encode("utf-8")) <= DESCRIPTION_MAX:
            return text
    data = text.encode("utf-8")[:DESCRIPTION_MAX]
    return data.decode("utf-8", errors="ignore").rsplit("\n", 1)[0]


def transcript_for_prompt(segments: list[dict], block_seconds: int = 30) -> str:
    """Merge Whisper segments into ~30s lines prefixed with the start time in seconds."""
    lines, current, start = [], [], None
    for seg in segments:
        if start is None:
            start = seg["start"]
        current.append(seg["text"].strip())
        if seg["end"] - start >= block_seconds:
            lines.append(f"[{int(start)}s] {' '.join(current)}")
            current, start = [], None
    if current:
        lines.append(f"[{int(start)}s] {' '.join(current)}")
    return "\n".join(lines)
