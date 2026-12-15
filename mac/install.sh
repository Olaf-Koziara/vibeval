#!/bin/bash
set -euo pipefail

DEST_DIR="$HOME/Library/LaunchAgents"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLISTS_DIR="$SCRIPT_DIR/plists"
UID_NUM="$(id -u)"

mkdir -p "$DEST_DIR"
mkdir -p "$HOME/.local/share/activity-lab/logs"
mkdir -p "$HOME/.local/share/activity-lab/outbox"

echo "=== Instalacja agentów Launchd dla Activity-Lab ==="

for plist in "$PLISTS_DIR"/*.plist; do
    name="$(basename "$plist")"
    target="$DEST_DIR/$name"
    label="${name%.plist}"

    # Bootout if loaded
    launchctl bootout "gui/$UID_NUM/$label" 2>/dev/null || true

    # Copy plist
    cp "$plist" "$target"
    chmod 644 "$target"

    # Bootstrap agent
    launchctl bootstrap "gui/$UID_NUM" "$target"
    echo " [OK] Zainstalowano i załadowano: $label"
done

echo ""
echo "Status uruchomionych usług:"
launchctl list | grep "com.olaf.activity-lab" || true
echo "Instalacja zakończona sukcesem."
