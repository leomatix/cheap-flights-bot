#!/usr/bin/env python3
"""flightbot/hello.py — test of sending a message to Telegram.

Loads .env (python-dotenv) and sends a test message to chat_id.
SAFETY RULES: never logs secret values — only the error type and
(if applicable) the HTTP code.
"""
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

# .env may live in the repo directory or the parent directory.
for env_path in (BASE_DIR / ".env", BASE_DIR.parent / ".env"):
    load_dotenv(env_path)

# Accepted variable names (fallbacks for different conventions).
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID") or os.getenv("CHAT_ID")


def _status(name: str, value: str | None) -> str:
    return f"{name}: {'present' if value else 'missing'}"


if not BOT_TOKEN or not CHAT_ID:
    missing = []
    if not BOT_TOKEN:
        missing.append("TELEGRAM_BOT_TOKEN/BOT_TOKEN")
    if not CHAT_ID:
        missing.append("TELEGRAM_CHAT_ID/CHAT_ID")
    print("Error: missing variables in .env:", ", ".join(missing))
    print(_status("TELEGRAM_BOT_TOKEN", BOT_TOKEN))
    print(_status("TELEGRAM_CHAT_ID", CHAT_ID))
    sys.exit(1)

url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
payload = {"chat_id": CHAT_ID, "text": "✅ Bot works. Telegram connection OK."}

try:
    r = httpx.post(url, json=payload, timeout=15)
    data = r.json()
except httpx.RequestError:
    print("Network error: could not reach api.telegram.org")
    sys.exit(1)
except ValueError:
    print(f"Error: response is not JSON (HTTP {r.status_code})")
    sys.exit(1)

# description comes from Telegram and never contains the token — safe to show.
if r.status_code != 200 or not data.get("ok"):
    desc = data.get("description", r.reason_phrase or "unknown error")
    print(f"Telegram API error: {desc} (HTTP {r.status_code})")
    sys.exit(1)

msg_id = data["result"]["message_id"]
print(f"Success: message sent to Telegram (message_id={msg_id}).")
