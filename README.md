# flightbot — Telegram flight-deals bot (Ryanair + Wizz Air)

A Telegram bot (aiogram 3, long polling) that monitors **cheap Ryanair and Wizz
Air flights from Poland** (default departure: Wrocław / WRO). It answers in
natural language with real prices from the airlines' APIs, builds country
rankings, tracks price alerts with push notifications, and keeps a short
conversation memory.

> **Note:** the bot replies in English; the slash-command names are original
> (Polish) and described below.

## How it works

- **Commands** — explicit slash commands for the most common tasks
  (`/sprawdz`, `/najtaniej`, `/alert`, …).
- **Natural language** — any non-command message is interpreted by DeepSeek
  into a structured intent (cheapest route, list of flights, ranking by
  country, airline check, …) and answered with real prices fetched from the
  providers.
- **Alerts** — persistent price alerts stored in SQLite. A background
  monitoring loop (asyncio, no APScheduler) re-checks active alerts every
  `CHECK_INTERVAL_MINUTES` (default 360 min) and notifies the chat when a
  price drops below a threshold or reaches a new low.
- **Access control** — only chats on the allowlist (the owner is always
  allowed) can talk to the bot. Unknown chats get "Access denied" and the
  owner is notified once per chat.

## Requirements

- Python 3.10+
- `pip install -r requirements.txt`:
  - `aiogram==3.31.0`
  - `httpx==0.28.1`
  - `python-dotenv==1.2.3`
- A Telegram bot token (from [@BotFather](https://t.me/BotFather))
- An optional DeepSeek API key (only needed for natural-language chat)

## Configuration

Copy `.env.example` to `.env` and fill in the values (or export the same
variables in the environment — environment variables take precedence):

```bash
cp .env.example .env
```

| Variable | Description |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Bot token from @BotFather (required) |
| `TELEGRAM_CHAT_ID` | Owner chat_id — always has access (required) |
| `ALLOWED_CHAT_IDS` | Comma-separated extra chat_ids; empty = owner only |
| `DEEPSEEK_API_KEY` | DeepSeek key for natural-language chat (optional) |
| `DEEPSEEK_BASE_URL` | Optional API base URL override (default `https://api.deepseek.com`) |
| `DEEPSEEK_MODEL` | Optional model override (default `deepseek-chat`) |
| `CHECK_INTERVAL_MINUTES` | Monitoring-loop interval in minutes (default `360`) |

Secrets are **never logged**. The log contains only operational messages.

## Running

Start the watchdog (keeps the bot alive across crashes):

```bash
bash start.sh
```

Other management scripts:

| Action | Command |
|---|---|
| **Start** | `bash start.sh` |
| **Stop** | `bash stop.sh` |
| **Status** | `bash status.sh` |

- `start.sh` launches the watchdog (`run_bot.sh`) in the background and saves
  its PID to `run_bot.pid`. The watchdog restarts the bot automatically after
  a crash.
- `status.sh` shows whether the watchdog and the bot are alive and the last 5
  lines of `bot.log`.
- Logs go to `bot.log`; the SQLite database (alerts + price history) lives in
  `flightbot.db`. Both are git-ignored.
- For testing without the watchdog: `python3 -m venv .venv && .venv/bin/pip
  install -r requirements.txt && .venv/bin/python main.py`.

## Bot commands

Commands work only for allowed chats (the owner plus `ALLOWED_CHAT_IDS`):

- `/start`, `/pomoc` — command list.
- `/sprawdz [DEP] ARR [dni]` — cheapest flight `DEP→ARR` within `dni` days
  (default 90). Examples: `/sprawdz BGY`, `/sprawdz VLC KRK 60`.
- `/najtaniej [dni]` — ranking of the cheapest destinations.
- `/alert <ARR> [cena]` — create an alert: with a threshold
  (`/alert VLC 100`) or in new-lowest mode (`/alert VLC`).
- `/alerty` — list active alerts (id, route, mode, last notified price).
- `/usun <id>` — deactivate an alert.
- `/teraz` — run one alert-check round immediately.
- `/zapytaj <question>` — natural-language query, e.g.
  `/zapytaj what's cheap to Spain?`.
- `/status` — bot version, destination count, provider response time.

You can also just type a plain question — the bot answers with real prices.

## How to add a destination

1. Add the airport to `DESTINATIONS` (and `COUNTRY`) in `config.py`, e.g.
   `"BCN": "Barcelona"`.
2. Restart the bot: `bash stop.sh && bash start.sh`.
3. The new destination shows up in `/najtaniej`, `/sprawdz` and `/alert`.

## Architecture

| File | Role |
|---|---|
| `config.py` | Secrets from env/`.env`, `DESTINATIONS` (IATA code → name), `COUNTRY` (code → country), allowlist, constants, version |
| `ryanair.py` | Ryanair provider: fare finder (one-way cheapest per route) + route availabilities; returns times and `airline="Ryanair"` |
| `wizz.py` | Wizz Air provider: farechart grid; `search_route` merges both airlines; throws `WizzUnavailable` on API errors |
| `chat.py` | DeepSeek interpretation of messages → structured intent; in-memory conversation memory (6-message window) |
| `main.py` | Bot: commands, `AccessMiddleware`, intent execution (`answer_query`), background monitoring loop |
| `storage.py` | SQLite (stdlib): `alerts` and `price_history` tables; one connection per operation |
| `alerts.py` | Alert-checking logic: threshold mode and new-lowest (baseline) mode |
| `run_bot.sh`, `start.sh`, `stop.sh`, `status.sh` | Watchdog + process management |
| `requirements.txt` | Python dependencies |
| `ryanair_sample.json`, `wizz_sample.json` | Example API responses (documentation/reference) |
| `hello.py` | Diagnostic: sends a test message to Telegram |

## Disclaimer

This project uses the **unofficial** Ryanair (Fare Finder) and Wizz Air
(farechart) web APIs — endpoints that are not documented, not guaranteed and
may change or break at any time. Prices shown are the APIs' returned values in
PLN (zł). This project is not affiliated with, endorsed by, or connected to
Ryanair or Wizz Air. Use at your own risk; the APIs may impose rate limits
(the Wizz endpoint rate-limits aggressively — the bot degrades gracefully
instead of bypassing it).

## Security

Secrets are read from **environment variables** (or `.env`), are never logged,
and are never written into source files. The git history contains no secret
values. `.env`, `*.db`, `bot.log` and Python cache files are git-ignored.

## Scope & Limitations

- **Airlines:** Ryanair + Wizz Air only, both via their unofficial public APIs (no official access).
- **Origin:** Poland — WRO (Wrocław) by default, or any of the 12 registered Polish airports.
- **Destinations:** Europe plus Egypt and Morocco (41 countries). No worldwide search.
- **Prices are "from" fares** and may differ at booking. The APIs are unofficial and may change or break without notice.
