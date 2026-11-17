# YouTube class automation

Runs every hour on this Mac. For each finished live stream on the channel it:

1. Downloads the audio and transcribes it with Whisper (locally, free).
2. Asks OpenAI for the verse, topic, where kirtan ends, chapters and key points.
3. Sets the title, e.g. `SB 1.2.1 happiness of soul, St.Luis, Oct 3 2026`.
4. Writes the description with clickable chapters (so viewers can skip the kirtan) and key points.
5. Adds the video to the right playlists, chosen by the AI from the channel's existing playlists.
6. Logs a row in a Google Sheet.

The location goes in the title only if the original stream title or description already has it.
Otherwise the row is marked `needs_location`, and someone fills in the **Location** cell.
The next run updates the title.

Trimming is not included yet (phase 2). The kirtan start and end times are already worked out and saved for it.

---

## One-time setup

### 1. Install
```bash
cd ~/Documents/youtube-class-automation
./setup.sh
brew install deno        # recommended: yt-dlp needs it to download from YouTube
```

### 2. Google Cloud (about 15 minutes)
1. Go to https://console.cloud.google.com and create a project, e.g. "Class automation".
2. **APIs & Services → Library**: enable **YouTube Data API v3** and **Google Sheets API**.
3. **APIs & Services → OAuth consent screen** (also called "Google Auth Platform"):
   - User type: **External**. Fill in the app name and your email.
   - Under **Audience**, click **Publish app** so it's **In production**.
     *If you leave it in "Testing", Google signs you out every 7 days and the automation stops.*
4. **Credentials → Create credentials → OAuth client ID → Desktop app**.
   Download the JSON and save it in this folder as **`client_secret.json`**.

You don't need a YouTube API key. The sign-in replaces it.

### 3. OpenAI key
Open `.env` and set `OPENAI_API_KEY=sk-...`

### 4. Google Sheet
Create a blank Google Sheet with the same Google account. Copy the ID from its URL
(`docs.google.com/spreadsheets/d/`**`THIS_PART`**`/edit`) into `google_sheet_id` in `config.yaml`.
The script creates a **Log** tab with the columns it needs.

### 5. Sign in to the channel
```bash
./run.sh auth
```
A browser window opens. Pick your Google account, then **choose Maharaj's channel** if YouTube asks which channel.
Google will warn "Google hasn't verified this app". That's expected for a private tool: click **Advanced → Go to (app name)**.
The command prints the channel name and its playlists.

### 6. Edit `config.yaml`
- `start_date`: the first day to process. Older videos are never touched.
- `default_timezone`: used only while a class has no location. Each class's date is worked out in its own location's timezone, which is looked up automatically.
- `title.examples`: paste 3–5 real titles from the channel. The AI copies their style.
- `playlist_choice.exclude`: any playlists the AI should never use (e.g. "Kirtans", "Shorts"). You don't list playlists otherwise: the AI chooses from the channel's own list.
- `title` templates: adjust if the format should differ.

### 7. Test on one real video without changing anything
```bash
./run.sh run --video VIDEO_ID --dry-run
```
`VIDEO_ID` is the part after `watch?v=` in a past class's URL. The first run downloads the Whisper model (~1.5 GB).
It prints the proposed title, playlist and description. Run it on 3–4 past classes and check the verses.
The transcript and AI result are cached, so re-running costs nothing. Add `--redo` to re-analyse.

### 8. Go live
```bash
./run.sh run                       # process all new streams since start_date, once
scripts/schedule.sh install        # then every hour automatically
```

---

## Day to day

Nothing to do, except check the sheet now and then. **Status** column:

| Status | Meaning | What to do |
|---|---|---|
| `done` | Title, description and playlists applied | Nothing |
| `needs_location` | Applied, but no location in the title | Type the place in **Location**. The next run fixes the title and re-checks the date in that place's timezone |
| `check_verse` | Applied, but the AI wasn't sure of the verse | Check the video. If wrong, fix **Verse** / **Topic**, set Status to `update` |
| `check_playlist` | No existing playlist fit | Type playlist names in **Playlists** (separate several with `\|`), set Status to `update` |
| `update` | Set by a person | Next run re-applies the row's Verse / Topic / Location / Timezone / Playlists |
| `error` | Something failed | Retried automatically up to 3 times. See **Notes** and `data/logs/run.log` |

If you change **Playlists**, the video is added to the new ones. Remove it from old ones by hand.
If a location's timezone is wrong, fix it in the **Timezone** cell (e.g. `Asia/Kolkata`) and set `update`, or add it under `locations` in `config.yaml` so it's always right.

## Costs
- YouTube API, Google Cloud, Google Sheets: **free**. About 100–200 units per class, plus ~1 unit per playlist when the playlist list refreshes (every 12 hours), against a free 10,000 per day.
- Whisper on this Mac: **free**. Takes a few minutes per class on Apple Silicon.
- OpenAI `gpt-5-mini`: about **1–2 cents per class**, roughly **$1/month** for 2 classes a day.
- Optional: `transcription.backend: openai` instead of local is ~$0.006/minute, about **$30/month**. Only worth it if this Mac can't do the work. It needs `brew install ffmpeg`.

## Useful commands
```bash
./run.sh run --dry-run            # what would happen to new streams, without changing anything
scripts/schedule.sh status        # is the hourly job installed / last exit code
scripts/schedule.sh uninstall     # stop the automation
tail -f data/logs/run.log         # watch what it's doing
```

## Troubleshooting
- **"Not signed in" / "sign-in has expired"**: run `./run.sh auth` again. If this happens weekly, the OAuth app is still in Testing (setup step 2.3).
- **Scheduled job logs `Operation not permitted`**: macOS is blocking background access to the Documents folder.
  Give **Full Disk Access** to `/bin/bash` in System Settings → Privacy & Security, or move this folder out of Documents (e.g. `~/youtube-class-automation`) and run `scripts/schedule.sh install` again.
- **Download errors ("Sign in to confirm you're not a bot", private video)**: `brew install deno`, update yt-dlp (`.venv/bin/pip install -U yt-dlp`). For private streams set `cookies_from_browser: chrome` in config.
- **Wrong date in titles**: check the row's **Timezone**. Add the location under `locations` in config to pin it.
- **AI picks odd playlists**: add them to `playlist_choice.exclude`, or set `max_per_video: 1`.
- The Mac must be awake for it to run. Missed hours run when it wakes.

## Files
- `config.yaml`: settings. `.env`: OpenAI key. `client_secret.json`: Google app. Keep these three private.
- `data/state.json`: what's been processed. `data/transcripts/`: cached transcripts (reused for trimming and notes later).
- `data/token.json`: Google sign-in. Delete it to sign out.
