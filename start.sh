#!/usr/bin/env bash
# start.sh — starts the watchdog (run_bot.sh) in the background and saves its PID.
set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$DIR/run_bot.pid"

if [ -f "$PID_FILE" ]; then
    WPID=$(cat "$PID_FILE")
    # kill -0 also returns 0 for zombies; zombies are not reaped (PID 1 = sleep infinity),
    # so we check the process state directly — a zombie (state "Z") counts as dead.
    if [ -d "/proc/$WPID" ] && [ "$(awk '{print $3}' "/proc/$WPID/stat" 2>/dev/null)" != "Z" ]; then
        echo "Watchdog is already running (PID $WPID)."
        exit 0
    fi
    echo "Stale PID file ($WPID) — dead or zombie, removing it."
    rm -f "$PID_FILE"
fi

nohup bash "$DIR/run_bot.sh" > /dev/null 2>&1 &
echo $! > "$PID_FILE"
echo "Watchdog started (PID $(cat "$PID_FILE")). The bot comes back automatically after a crash."
