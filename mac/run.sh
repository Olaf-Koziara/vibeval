#!/bin/bash
# Uruchamia moduł Activity-Lab z konfiguracją z ~/.config/activity-lab/env.
# Użycie: run.sh <moduł> [argumenty...]   np. run.sh ingest, run.sh report --save
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
set -a; . "$HOME/.config/activity-lab/env"; set +a
mod="$1"; shift
exec "$ROOT/.venv/bin/python" -m "activity_lab.$mod" "$@"
