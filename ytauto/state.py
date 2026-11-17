"""Local record of what has been processed (data/state.json)."""
from __future__ import annotations

import json
import os
from pathlib import Path


class State:
    def __init__(self, path: Path):
        self.path = path
        self.data: dict = json.loads(path.read_text()) if path.exists() else {}

    def peek(self, video_id: str) -> dict:
        return self.data.get(video_id, {})

    def entry(self, video_id: str) -> dict:
        return self.data.setdefault(video_id, {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False))
        os.replace(tmp, self.path)
