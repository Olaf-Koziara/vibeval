#!/usr/bin/env bash
set -euo pipefail

mkdir -p "$HOME/.activity-lab"
BRIEF_FILE="$HOME/.activity-lab/brief.md"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if "$HERE/run.sh" brief > "$BRIEF_FILE.tmp" 2>/dev/null; then
    mv "$BRIEF_FILE.tmp" "$BRIEF_FILE"
    osascript -e 'display notification "Poranny brief jest gotowy w ~/.activity-lab/brief.md" with title "Activity-Lab Brief" sound name "Glass"' 2>/dev/null || true
    echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] Wygenerowano poranny brief do $BRIEF_FILE"
else
    rm -f "$BRIEF_FILE.tmp"
    echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] Nie udało się wygenerować briefu." >&2
fi
