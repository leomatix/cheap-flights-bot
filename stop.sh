#!/usr/bin/env bash
# stop.sh — stops the watchdog (run_bot.sh) and the bot (main.py).
set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$DIR/run_bot.pid"

if [ -f "$PID_FILE" ]; then
    WPID=$(cat "$PID_FILE")
    if kill -0 "$WPID" 2>/dev/null; then
        kill "$WPID" 2>/dev/null && echo "Watchdog stopped (PID $WPID)."
    else
        echo "Watchdog (PID $WPID) was not running."
    fi
    rm -f "$PID_FILE"
else
    echo "No watchdog PID file."
fi

# The [m]ain.py pattern keeps pkill from killing this script's own shell.
if pkill -f "[m]ain.py" 2>/dev/null; then
    echo "Bot stopped (main.py)."
else
    echo "No main.py process running."
fi
exit 0
