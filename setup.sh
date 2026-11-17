#!/bin/bash
# One-time install: Python environment and starter config files.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

PY="$(command -v python3.12 || command -v python3.11 || true)"
if [ -z "$PY" ]; then
  echo "Needs Python 3.11 or 3.12. Install with: brew install python@3.12"
  exit 1
fi

"$PY" -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt

[ -f config.yaml ] || cp config.example.yaml config.yaml
[ -f .env ] || { cp .env.example .env; chmod 600 .env; }
mkdir -p data
chmod +x run.sh scripts/*.sh

echo "Installed."
command -v deno >/dev/null || echo "Recommended: brew install deno   (yt-dlp uses it to download from YouTube reliably)"
