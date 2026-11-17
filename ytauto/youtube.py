"""Google sign-in and YouTube Data API calls."""
from __future__ import annotations

from datetime import datetime

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from .config import DATA, ROOT

SCOPES = [
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/spreadsheets",
]
CLIENT_SECRET = ROOT / "client_secret.json"
TOKEN = DATA / "token.json"


def get_credentials(interactive: bool = False) -> Credentials:
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save(creds)
            return creds
        except RefreshError:
            if not interactive:
                raise SystemExit("Google sign-in has expired or was revoked. Run: ./run.sh auth")
    if not interactive:
        raise SystemExit("Not signed in to Google yet. Run: ./run.sh auth")
    if not CLIENT_SECRET.exists():
        raise SystemExit(f"Missing {CLIENT_SECRET}. Download the OAuth client JSON from Google Cloud (see README).")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    _save(creds)
    return creds


def _save(creds: Credentials) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    TOKEN.write_text(creds.to_json())
    TOKEN.chmod(0o600)


class YouTube:
    def __init__(self, creds: Credentials):
        self.api = build("youtube", "v3", credentials=creds, cache_discovery=False)

    def channel(self) -> dict:
        resp = self.api.channels().list(part="snippet,contentDetails", mine=True).execute()
        if not resp.get("items"):
            raise SystemExit("This Google sign-in has no YouTube channel. Run ./run.sh auth and pick the channel's account.")
        return resp["items"][0]

    def recent_videos(self, since: datetime, max_pages: int = 4) -> list[dict]:
        """Videos from the channel's uploads list, newest first, back to `since`."""
        uploads = self.channel()["contentDetails"]["relatedPlaylists"]["uploads"]
        since_iso = since.strftime("%Y-%m-%dT%H:%M:%SZ")
        ids, token = [], None
        for _ in range(max_pages):
            resp = self.api.playlistItems().list(
                part="contentDetails", playlistId=uploads, maxResults=50, pageToken=token
            ).execute()
            items = resp.get("items", [])
            ids += [it["contentDetails"]["videoId"] for it in items]
            published = [it["contentDetails"].get("videoPublishedAt", "") for it in items]
            token = resp.get("nextPageToken")
            if not token or (published and min(published) < since_iso):
                break
        return self.get_videos(ids)

    def get_videos(self, ids: list[str]) -> list[dict]:
        out = []
        for i in range(0, len(ids), 50):
            resp = self.api.videos().list(
                part="snippet,liveStreamingDetails,contentDetails,status", id=",".join(ids[i : i + 50])
            ).execute()
            out += resp.get("items", [])
        return out

    def playlists(self) -> list[dict]:
        """All of the channel's playlists: id, title, description, video count."""
        found, token = [], None
        while True:
            resp = self.api.playlists().list(
                part="snippet,contentDetails", mine=True, maxResults=50, pageToken=token
            ).execute()
            for p in resp.get("items", []):
                found.append({
                    "id": p["id"],
                    "title": p["snippet"]["title"],
                    "description": p["snippet"].get("description", ""),
                    "count": p.get("contentDetails", {}).get("itemCount", 0),
                })
            token = resp.get("nextPageToken")
            if not token:
                return found

    def playlist_sample_titles(self, playlist_id: str, n: int = 5) -> list[str]:
        resp = self.api.playlistItems().list(part="snippet", playlistId=playlist_id, maxResults=n).execute()
        titles = [it["snippet"]["title"] for it in resp.get("items", [])]
        return [t for t in titles if t not in ("Private video", "Deleted video")]

    def update_video(self, video_id: str, title: str, description: str) -> None:
        # videos.update replaces the whole snippet, so resend the fields we want to keep.
        current = self.api.videos().list(part="snippet", id=video_id).execute()["items"][0]["snippet"]
        snippet = {"title": title, "description": description, "categoryId": current["categoryId"]}
        for key in ("tags", "defaultLanguage", "defaultAudioLanguage"):
            if key in current:
                snippet[key] = current[key]
        self.api.videos().update(part="snippet", body={"id": video_id, "snippet": snippet}).execute()

    def add_to_playlist(self, playlist_id: str, video_id: str) -> bool:
        existing = self.api.playlistItems().list(
            part="id", playlistId=playlist_id, videoId=video_id, maxResults=1
        ).execute()
        if existing.get("items"):
            return False
        self.api.playlistItems().insert(
            part="snippet",
            body={"snippet": {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}},
        ).execute()
        return True
