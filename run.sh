#!/bin/bash
# Entry point for people and for the schedule. Usage: ./run.sh auth | ./run.sh run [--dry-run] [--video ID]
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"   # launchd starts with a bare PATH
exec "$DIR/.venv/bin/python" -m ytauto "$@"
