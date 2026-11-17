"""Download a stream's audio and turn it into timestamped text."""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger("ytauto")

_local_model = None


def download_audio(video_id: str, out_dir: Path, cookies_from_browser: str = "") -> Path:
    import yt_dlp

    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        "format": "bestaudio[ext=m4a]/bestaudio",
        "outtmpl": str(out_dir / f"{video_id}.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }
    if cookies_from_browser:  # needed only if the streams are private
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
        return Path(ydl.prepare_filename(info))


def transcribe(audio: Path, cfg: dict) -> list[dict]:
    tcfg = cfg["transcription"]
    if tcfg["backend"] == "openai":
        return _transcribe_openai(audio, tcfg.get("language") or None)
    return _transcribe_local(audio, tcfg["local_model"], tcfg.get("language") or None)


def _transcribe_local(audio: Path, model_name: str, language: str | None) -> list[dict]:
    global _local_model
    from faster_whisper import WhisperModel

    if _local_model is None:
        log.info("Loading Whisper model %s (downloads once, ~1.5 GB)", model_name)
        _local_model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _info = _local_model.transcribe(
        str(audio),
        language=language,               # fixed language: auto-detect gets confused by kirtan at the start
        vad_filter=True,
        condition_on_previous_text=False,  # avoids repeated-text loops during music
        beam_size=1,
    )
    return [{"start": round(s.start, 1), "end": round(s.end, 1), "text": s.text.strip()} for s in segments]


def _transcribe_openai(audio: Path, language: str | None, chunk_seconds: int = 1200) -> list[dict]:
    """OpenAI's API takes files up to 25 MB, so split into 20-minute mono MP3 chunks first."""
    from openai import OpenAI

    if not shutil.which("ffmpeg"):
        raise SystemExit("The openai transcription backend needs ffmpeg: brew install ffmpeg")
    client = OpenAI()
    out: list[dict] = []
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-i", str(audio), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k",
             "-f", "segment", "-segment_time", str(chunk_seconds), str(Path(tmp) / "chunk_%03d.mp3")],
            check=True,
        )
        for i, chunk in enumerate(sorted(Path(tmp).glob("chunk_*.mp3"))):
            offset = i * chunk_seconds
            with open(chunk, "rb") as f:
                kwargs = {"language": language} if language else {}
                resp = client.audio.transcriptions.create(
                    model="whisper-1", file=f, response_format="verbose_json",
                    timestamp_granularities=["segment"], **kwargs,
                )
            for s in resp.segments or []:
                out.append({"start": round(s.start + offset, 1), "end": round(s.end + offset, 1), "text": s.text.strip()})
    return out
