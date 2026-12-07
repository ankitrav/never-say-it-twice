#!/bin/sh
# Runs one Ledger hook: sh run.sh <event>. Hook JSON arrives on stdin.
# Fail safe: without python3 it prints one clear note at session start and
# otherwise does nothing, so Claude Code keeps working.
root="$(cd "$(dirname "$0")/.." && pwd)"
event="$1"
if ! command -v python3 >/dev/null 2>&1; then
  if [ "$event" = "session_start" ]; then
    echo "Ledger plugin: python3 is not installed, so Ledger is off for this session. Install Python 3.9 or newer to use it."
  fi
  exit 0
fi
# -I: isolated mode, so nothing in the project (a ledger/ folder, PYTHON* settings) can shadow the plugin.
exec python3 -I -B -c 'import sys; sys.path.insert(0, sys.argv[1]); from ledger.hookmain import main; sys.exit(main(sys.argv[2]))' "$root" "$event"
