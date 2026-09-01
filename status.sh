#!/usr/bin/env bash
# status.sh — watchdog + bot status, last 5 lines of bot.log.
# Security: does not print secrets (the log never contains the token/chat_id).
set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$DIR/run_bot.pid"
LOG="$DIR/bot.log"

echo "=== Watchdog (run_bot.sh) ==="
if [ -f "$PID_FILE" ]; then
    WPID=$(cat "$PID_FILE")
    if kill -0 "$WPID" 2>/dev/null; then
        echo "alive, PID: $WPID"
    else
        echo "NOT running (PID $WPID from the file is dead)"
    fi
else
    echo "no PID file ($PID_FILE) — watchdog was not started via start.sh"
fi

echo "=== Bot (main.py) ==="
BOT_PIDS=$(pgrep -f "[m]ain.py" || true)
if [ -n "$BOT_PIDS" ]; then
    echo "alive, PID: $(echo "$BOT_PIDS" | tr '\n' ' ')"
else
    echo "NOT running"
fi

echo "=== Last 5 lines of bot.log ==="
tail -n 5 "$LOG" 2>/dev/null || echo "no bot.log"
