#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
set -a; . "$HOME/.config/activity-lab/env"; set +a
exec /opt/homebrew/bin/python3.13 "$ROOT/mac/exporter.py" "$@"
