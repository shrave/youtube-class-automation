"""Google Sheet log: one row per video. People fill in Location or fix rows here."""
from __future__ import annotations

from googleapiclient.discovery import build

TAB = "Log"
HEADERS = [
    "Video ID", "Link", "Stream date", "Original title", "New title", "Verse", "Topic",
    "Location", "Timezone", "Playlists", "Verse confidence", "Status", "Notes", "Updated",
]
PLAYLIST_SEP = " | "   # several playlists in one cell: "Srimad Bhagavatam | St. Louis 2026"
LAST_COL = chr(ord("A") + len(HEADERS) - 1)


class Sheet:
    def __init__(self, creds, sheet_id: str):
        self.api = build("sheets", "v4", credentials=creds, cache_discovery=False).spreadsheets()
        self.id = sheet_id
        self._ensure_tab()

    def _ensure_tab(self) -> None:
        meta = self.api.get(spreadsheetId=self.id, fields="sheets.properties.title").execute()
        if TAB not in [s["properties"]["title"] for s in meta.get("sheets", [])]:
            self.api.batchUpdate(
                spreadsheetId=self.id, body={"requests": [{"addSheet": {"properties": {"title": TAB}}}]}
            ).execute()
        header = self.api.values().get(spreadsheetId=self.id, range=f"{TAB}!A1:{LAST_COL}1").execute().get("values")
        if header != [HEADERS]:
            self._write(1, HEADERS)

    def rows(self) -> list[dict]:
        values = self.api.values().get(spreadsheetId=self.id, range=f"{TAB}!A2:{LAST_COL}").execute().get("values", [])
        out = []
        for i, row in enumerate(values, start=2):
            row = (row + [""] * len(HEADERS))[: len(HEADERS)]
            record = dict(zip(HEADERS, (str(v) for v in row)))
            record["_row"] = i
            out.append(record)
        return out

    def upsert(self, record: dict) -> None:
        values = [str(record.get(h, "") or "") for h in HEADERS]
        for row in self.rows():
            if row["Video ID"] == record["Video ID"]:
                self._write(row["_row"], values)
                return
        self.api.values().append(
            spreadsheetId=self.id, range=f"{TAB}!A1", valueInputOption="RAW",
            insertDataOption="INSERT_ROWS", body={"values": [values]},
        ).execute()

    def _write(self, row_number: int, values: list[str]) -> None:
        self.api.values().update(
            spreadsheetId=self.id, range=f"{TAB}!A{row_number}:{LAST_COL}{row_number}",
            valueInputOption="RAW", body={"values": [values]},
        ).execute()
