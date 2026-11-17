#!/bin/bash
# Run the automation every hour on this Mac (missed runs while asleep happen on wake).
#   scripts/schedule.sh install [seconds]   default 3600
#   scripts/schedule.sh uninstall
#   scripts/schedule.sh status
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.ytauto.classes"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

case "${1:-}" in
  install)
    INTERVAL="${2:-3600}"
    mkdir -p "$HOME/Library/LaunchAgents" "$DIR/data/logs"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$DIR/run.sh</string><string>run</string></array>
  <key>StartInterval</key><integer>$INTERVAL</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$DIR/data/logs/launchd.out.log</string>
  <key>StandardErrorPath</key><string>$DIR/data/logs/launchd.err.log</string>
</dict>
</plist>
EOF
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    launchctl bootstrap "$DOMAIN" "$PLIST"
    echo "Scheduled every $INTERVAL seconds. Logs: $DIR/data/logs/"
    ;;
  uninstall)
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Schedule removed."
    ;;
  status)
    launchctl print "$DOMAIN/$LABEL" 2>/dev/null | grep -E "state|last exit code|run interval" || echo "Not scheduled."
    ;;
  *)
    echo "Usage: $0 install [seconds] | uninstall | status"
    exit 1
    ;;
esac
