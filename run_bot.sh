#!/usr/bin/env bash
# run_bot.sh — watchdog: keeps the bot alive.
# The loop restarts the bot after a crash. sleep 5 prevents a hot restart loop
# on a startup error. Run it via start.sh (in the background).
set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR" || exit 1

# Dependencies live in a local venv (on disk — survives container recreation).
PY=".venv/bin/python"
if [ ! -x "$PY" ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S') run_bot: missing $PY. Create it: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >> bot.log
    exit 1
fi

while true; do
    "$PY" main.py >> bot.log 2>&1
    echo "$(date '+%Y-%m-%d %H:%M:%S') run_bot: bot exited (code $?), restarting in 5 s" >> bot.log
    sleep 5
done
