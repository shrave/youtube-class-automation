"""Command line.

    ./run.sh auth                          sign in to Google once, list the channel's playlists
    ./run.sh run                           process new streams (this is what the schedule runs)
    ./run.sh run --dry-run                 show what would change, change nothing
    ./run.sh run --video VIDEO_ID          process one specific video
    ./run.sh run --video VIDEO_ID --redo   re-transcribe and re-analyse it from scratch
"""
from __future__ import annotations

import argparse
import fcntl
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from zoneinfo import ZoneInfo

from . import formatting as fmt
from .config import DATA, load_config
from .lookups import PlaylistCatalog, Timezones, valid_timezone
from .state import State

log = logging.getLogger("ytauto")

# Statuses after which a video is left alone (unless someone edits its sheet row).
SETTLED = {"done", "needs_location", "check_verse", "check_playlist"}


def setup_logging() -> None:
    (DATA / "logs").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            RotatingFileHandler(DATA / "logs" / "run.log", maxBytes=2_000_000, backupCount=3),
            logging.StreamHandler(sys.stdout),
        ],
    )
    for noisy in ("googleapiclient.discovery_cache", "httpx", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def split_playlists(cell: str) -> list[str]:
    from .sheet import PLAYLIST_SEP

    return [p.strip() for p in cell.split(PLAYLIST_SEP.strip()) if p.strip()]


class Runner:
    def __init__(self, cfg: dict, dry_run: bool):
        from .youtube import YouTube, get_credentials

        self.cfg = cfg
        self.dry_run = dry_run
        creds = get_credentials()
        self.yt = YouTube(creds)
        self.sheet = None
        if not cfg["google_sheet_id"]:
            log.warning("google_sheet_id is not set: results go to the log only, and nobody can fill in locations.")
        elif not dry_run:
            from .sheet import Sheet

            self.sheet = Sheet(creds, cfg["google_sheet_id"])
        self.state = State(DATA / "state.json")
        self.catalog = PlaylistCatalog(self.yt, cfg)
        self.timezones = Timezones(cfg)

    @staticmethod
    def local_dt(st: dict, tz_name: str) -> datetime:
        return datetime.fromisoformat(st["stream_start"]).astimezone(ZoneInfo(tz_name))

    # ---------- finding work ----------

    def new_streams(self) -> list[dict]:
        default_tz = ZoneInfo(self.cfg["default_timezone"])
        since = datetime.fromisoformat(self.cfg["start_date"]).replace(tzinfo=default_tz).astimezone(timezone.utc)
        now = datetime.now(timezone.utc)
        wait = timedelta(minutes=self.cfg["min_minutes_after_end"])
        out = []
        for v in self.yt.recent_videos(since):
            live = v.get("liveStreamingDetails") or {}
            if not live.get("actualStartTime") or not live.get("actualEndTime"):
                continue  # not a stream, or still live / upcoming
            if datetime.fromisoformat(live["actualStartTime"]) < since:
                continue
            if now - datetime.fromisoformat(live["actualEndTime"]) < wait:
                continue  # give YouTube time to finish processing the recording
            if v.get("status", {}).get("uploadStatus") in ("failed", "rejected", "deleted"):
                continue
            st = self.state.peek(v["id"])
            if st.get("status") in SETTLED or st.get("attempts", 0) >= self.cfg["max_attempts"]:
                continue
            out.append(v)
        return sorted(out, key=lambda v: v["liveStreamingDetails"]["actualStartTime"])

    # ---------- processing ----------

    def process(self, video: dict, redo: bool = False) -> None:
        from .analyze import analyze

        vid = video["id"]
        st = self.state.entry(vid)
        snippet = video["snippet"]
        live = video.get("liveStreamingDetails") or {}
        st.setdefault("original_title", snippet["title"])
        st.setdefault("original_description", snippet.get("description", ""))
        st["stream_start"] = live.get("actualStartTime") or snippet["publishedAt"]
        st["duration"] = fmt.parse_duration(video.get("contentDetails", {}).get("duration"))
        if redo:
            st.pop("analysis", None)
        log.info("%s: processing %r", vid, st["original_title"])
        try:
            segments = self.transcript(vid, redo)
            if "analysis" not in st:
                log.info("%s: analysing transcript with OpenAI", vid)
                st["analysis"] = analyze(
                    self.cfg, segments,
                    title=st["original_title"], description=st["original_description"],
                    stream_date=self.local_dt(st, self.cfg["default_timezone"]).strftime("%Y-%m-%d"),
                    duration=st["duration"],
                    playlist_names=list(self.catalog.ids_by_title()),
                    playlists_text=self.catalog.for_prompt(),
                )
                self.state.save()
            a = st["analysis"]
            self.timezones.remember(a.get("location"), a.get("timezone"))
            self.apply(vid, st)
        except Exception as exc:  # one bad video shouldn't stop the others
            log.exception("%s: failed", vid)
            if self.dry_run:
                return
            st["attempts"] = st.get("attempts", 0) + 1
            st["status"] = "error"
            st["error"] = str(exc)[:500]
            self.state.save()
            if self.sheet:
                try:
                    self.sheet.upsert({
                        "Video ID": vid, "Link": f"https://youtu.be/{vid}", "Original title": st["original_title"],
                        "Status": "error", "Notes": f"Attempt {st['attempts']}: {st['error']}",
                        "Updated": datetime.now(ZoneInfo(self.cfg["default_timezone"])).strftime("%Y-%m-%d %H:%M"),
                    })
                except Exception:
                    log.exception("%s: could not write error to sheet", vid)

    def transcript(self, vid: str, redo: bool = False) -> list[dict]:
        from .transcribe import download_audio, transcribe

        path = DATA / "transcripts" / f"{vid}.json"
        if path.exists() and not redo:
            return json.loads(path.read_text())
        path.parent.mkdir(parents=True, exist_ok=True)
        log.info("%s: downloading audio", vid)
        audio = download_audio(vid, DATA / "audio", self.cfg["transcription"]["cookies_from_browser"])
        try:
            log.info("%s: transcribing (%s)", vid, self.cfg["transcription"]["backend"])
            segments = transcribe(audio, self.cfg)
        finally:
            audio.unlink(missing_ok=True)
        if not segments:
            raise RuntimeError("Transcript came back empty")
        path.write_text(json.dumps(segments, ensure_ascii=False))
        return segments

    def apply(self, vid: str, st: dict, override: dict | None = None, reviewed: bool = False) -> None:
        o = override or {}
        a = st["analysis"]
        verse = o["verse"] if "verse" in o else a.get("verse")
        topic = o.get("topic") or a["topic"]
        location = o.get("location") or a.get("location")
        tz_name = o.get("timezone") if valid_timezone(o.get("timezone")) else self.timezones.for_location(location)
        reviewed = reviewed or st.get("reviewed", False)

        # Playlists: AI's choice (capped), or exactly what a person typed in the sheet.
        known = self.catalog.ids_by_title()
        if "playlists" in o:
            wanted = o["playlists"]
        else:
            wanted = (a.get("playlists") or [])[: int(self.cfg["playlist_choice"]["max_per_video"])]
        playlists = [p for p in dict.fromkeys(wanted) if p in known]
        notes = [a.get("notes", "")] if a.get("notes") else []
        missing = [p for p in wanted if p not in known]
        if missing:
            notes.append(f"Playlist not found on channel: {', '.join(missing)}")

        local = self.local_dt(st, tz_name)
        title = fmt.build_title(self.cfg["title"], verse, topic, location, local.strftime(self.cfg["title"]["date_format"]))
        dcfg = self.cfg["description"]
        description = fmt.build_description(
            title=title,
            chapters=fmt.clean_chapters(a.get("chapters", []), st["duration"]),
            key_points=a.get("key_points", []),
            header=dcfg["header"], footer=dcfg["footer"],
            original=st["original_description"] if dcfg["keep_original"] else "",
        )

        if not location:
            status = "needs_location"
        elif a.get("verse_confidence") == "low" and not reviewed:
            status = "check_verse"
        elif not playlists and not reviewed:
            status = "check_playlist"
        else:
            status = "done"

        if self.dry_run:
            print(f"\n===== {vid}  https://youtu.be/{vid}")
            print(f"Old title : {st['original_title']}")
            print(f"New title : {title}")
            print(f"Location  : {location or '(none - a person fills it in)'}   timezone: {tz_name}")
            print(f"Playlists : {', '.join(playlists) or '(none)'}")
            print(f"Verse     : {verse} (confidence: {a.get('verse_confidence')})")
            print(f"Lecture   : {fmt.format_ts(a.get('lecture_start_seconds', 0))} -> "
                  f"{fmt.format_ts(a.get('lecture_end_seconds', 0))}")
            print(f"Status    : {status}")
            if notes:
                print(f"Notes     : {' / '.join(notes)}")
            print(f"--- description ---\n{description}\n")
            return

        self.yt.update_video(vid, title, description)
        added = [p for p in playlists if self.yt.add_to_playlist(known[p], vid)]
        st.update(
            status=status, title=title, verse=verse, topic=topic, location=location, timezone=tz_name,
            playlists=playlists, reviewed=reviewed, attempts=0, error=None,
            applied_at=datetime.now(timezone.utc).isoformat(),
        )
        self.state.save()
        log.info("%s: %s -> %r%s", vid, status, title, f" (added to {', '.join(added)})" if added else "")
        if self.sheet:
            from .sheet import PLAYLIST_SEP

            self.sheet.upsert({
                "Video ID": vid, "Link": f"https://youtu.be/{vid}",
                "Stream date": local.strftime("%Y-%m-%d %H:%M"),
                "Original title": st["original_title"], "New title": title,
                "Verse": verse or "", "Topic": topic, "Location": location or "", "Timezone": tz_name,
                "Playlists": PLAYLIST_SEP.join(playlists),
                "Verse confidence": a.get("verse_confidence", ""), "Status": status, "Notes": " / ".join(notes),
                "Updated": datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m-%d %H:%M"),
            })

    def reapply_from_sheet(self) -> None:
        """Pick up human edits: a filled-in Location, or any row whose Status was set to 'update'."""
        if not self.sheet:
            return
        for row in self.sheet.rows():
            vid, status = row["Video ID"].strip(), row["Status"].strip().lower()
            st = self.state.peek(vid)
            if not st.get("analysis"):
                continue
            if status == "update":
                reviewed = True
            elif status == "needs_location" and row["Location"].strip():
                reviewed = False
            else:
                continue
            location = row["Location"].strip()
            override = {
                "verse": row["Verse"].strip() or None,
                "topic": row["Topic"].strip(),
                "location": location,
                "playlists": split_playlists(row["Playlists"]),
            }
            # Use a typed Timezone only if the location didn't change; a new location gets its own lookup.
            if (location or None) == st.get("location") and row["Timezone"].strip():
                override["timezone"] = row["Timezone"].strip()
            log.info("%s: applying edits from the sheet", vid)
            try:
                self.apply(vid, st, override, reviewed=reviewed)
            except Exception:
                log.exception("%s: could not apply sheet edits", vid)


def cmd_auth() -> None:
    from .youtube import YouTube, get_credentials

    yt = YouTube(get_credentials(interactive=True))
    print(f"Signed in. Channel: {yt.channel()['snippet']['title']}")
    playlists = yt.playlists()
    print(f"{len(playlists)} playlists found (the AI picks from these; exclude any under playlist_choice.exclude):")
    for p in sorted(playlists, key=lambda p: p["title"]):
        print(f"  - {p['title']} ({p['count']} videos)")


def cmd_run(args) -> None:
    cfg = load_config()
    DATA.mkdir(parents=True, exist_ok=True)
    lock = open(DATA / "run.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.info("Another run is still going; skipping this one.")
        return

    runner = Runner(cfg, args.dry_run)
    if not args.dry_run:
        runner.reapply_from_sheet()
    if args.video:
        videos = runner.yt.get_videos([args.video])
        if not videos:
            raise SystemExit(f"Video {args.video} not found on this channel.")
    else:
        videos = runner.new_streams()
    if args.limit:
        videos = videos[: args.limit]
    log.info("%d stream(s) to process%s", len(videos), " (dry run)" if args.dry_run else "")
    for video in videos:
        runner.process(video, redo=args.redo)


def main() -> None:
    parser = argparse.ArgumentParser(prog="ytauto", description="Automate titles, descriptions and playlists for class streams.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth", help="sign in to Google (once)")
    run = sub.add_parser("run", help="process new streams")
    run.add_argument("--dry-run", action="store_true", help="show changes without applying them")
    run.add_argument("--video", help="process this one video ID")
    run.add_argument("--redo", action="store_true", help="re-transcribe and re-analyse instead of using cached results")
    run.add_argument("--limit", type=int, help="process at most N videos")
    args = parser.parse_args()

    setup_logging()
    if args.cmd == "auth":
        cmd_auth()
    else:
        cmd_run(args)


if __name__ == "__main__":
    main()
