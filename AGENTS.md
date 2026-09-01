# AGENTS.md — flightbot project memory (single source of truth)

> This is the only document describing the CURRENT STATE of the code. This file
> is the current state; see here first.

## Goal

A Telegram bot (aiogram 3, long polling) monitoring **cheap Ryanair + Wizz Air
flights from Poland** (default WRO). Features: price checking, country
rankings, price alerts with notifications, natural-language chat (DeepSeek),
full flight lists per route, multiple users (allowlist).

## Architecture (file → role)

| File | Role |
|---|---|
| `config.py` | Secrets from env/`.env`; `DESTINATIONS` (code→name, **148 codes/41 countries**), `COUNTRY` (code→country), `COUNTRY_TO_CODES` (derived from COUNTRY); `ALLOWED` (set of chat_id, owner always); `AIRLINE="Ryanair"`, `DEFAULT_DEPARTURE="WRO"`, `DEFAULT_DAYS=90`; `BOT_VERSION` (**unsynced — still "0.6.0"**). |
| `ryanair.py` | Ryanair provider: fare finder (services-api) + availabilities (www). `get_cheapest` (window minimum), `get_all` (1 cheapest per destination), `get_flights` (all dates: availabilities + 1 call per date, sem 5). Results carry `dep_time`/`arr_time`, `airline="Ryanair"`. |
| `wizz.py` | Wizz provider: farechart. `get_cheapest`, `get_flights` (grid per date), `search_route` (merged Ryanair+Wizz for a route), `get_ranking_with_wizz`. `WizzUnavailable` on API error. **Results without `dep_time`/`arr_time` (None)**. |
| `chat.py` | Speech interpretation: `interpret(text, today, history)` via DeepSeek → intent JSON; per-chat_id conversation memory (6-message window, in-memory); `_build_messages`, `_parse`. |
| `main.py` | Bot: commands, access middleware (`AccessMiddleware`), `answer_query` (intent execution), monitoring loop (asyncio, `CHECK_INTERVAL_MINUTES` default 360), new-user reporting. |
| `storage.py` | SQLite (stdlib): tables `alerts`, `price_history`; one connection per operation. `list_alerts(chat_id=None)` = all chats. |
| `alerts.py` | Notification logic: `check_all_alerts(bot)` — iterates alerts of ALL chats; threshold mode (price≤threshold and new lower) and new-lowest (baseline) mode. |
| `run_bot.sh` / `start.sh` / `stop.sh` / `status.sh` | Watchdog + process management (start/stop/status). |
| `requirements.txt` | aiogram==3.31.0, httpx==0.28.1, python-dotenv==1.2.3. |
| `README.md` | Usage instructions for humans. |

## Data sources

**Ryanair** — `GET https://services-api.ryanair.com/farfnd/v4/oneWayFares`
(params: `departureAirportIataCode`, `outboundDepartureDateFrom/To`, `market=en-gb`,
`adultPaxCount=1`). No key, prices **PLN** (`price.value`), returns **times**
(`departureDate`/`arrivalDate` ISO). Returns the **cheapest per destination in
the window** (one call without `arrivalAirportIataCode` = all destinations).
Route flight dates: `GET https://www.ryanair.com/api/farfnd/v4/oneWayFares/{dep}/{arr}/availabilities`
→ list of dates (no prices). Browser-like User-Agent.

**Wizz Air** — `POST https://be.wizzair.com/29.14.0/Api/asset/farechart`
(no key, prices **PLN** in `price.amount`). **dayInterval 3–10 (max 10)**; coverage
~`2·interval+1` days around `date` (10 → ~21 days); throttle **0.7 s** between calls.
**NO times** (date-only). `priceType="noData"` = no flight. **search→429 and timetable→400 —
unused** (do not bypass 429). Version 29.14.0 taken from the frontend — may change.
**Gotcha:** farechart ignores `departureStation` on a non-existent route
(KRK→ATH returns KTW→ATH) — results are filtered by the response fields.
Confirmed Wizz routes from WRO: `WIZZ_ROUTES = {WRO-EIN, WRO-LTN, WRO-DTM}`.

## Configuration / secrets

- File: `.env` in the repo dir (fallback: parent dir). `load_dotenv` with
  `override=False` (container env takes precedence).
- Variables: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (owner), `DEEPSEEK_API_KEY`,
  `ALLOWED_CHAT_IDS` (comma-separated chat_ids; empty = owner only), optional
  `DEEPSEEK_BASE_URL`, `DEEPSEEK_MODEL` (deepseek-chat), `CHECK_INTERVAL_MINUTES` (360).
- **NEVER log secret values** (token, key). In logs/reports use only variable
  names and statuses. chat_id/first_name/username are OK.

## Commands and intents

Telegram commands (only for `config.ALLOWED`): `/start`+`/pomoc`, `/sprawdz [DEP] ARR [dni]`,
`/najtaniej [dni]`, `/status`, `/alert <ARR> [cena]`, `/alerty`, `/usun <id>`, `/teraz`,
`/zapytaj <tekst>`. Any message without "/" → chat (DeepSeek). Unknown chat →
"Access denied" + owner notification (once per chat) + log.

Chat intents (JSON from `chat.interpret`):
- `cheapest_route` — ONE cheapest on a route ("what's cheap to X", "cheapest", "X next month").
- `list_flights` — LIST of dates ("list flights to X", "all flights", "which days fly") — sorted by date, cap 20 + "… and N more.", cheapest ⭐+<b>.
- `cheapest_anywhere` — ranking ("what's cheap to <country>") — 1 cheapest per destination, sorted by price, header "this is NOT all flights" + hint "show flights to Valencia".
- `cheapest_single` — global minimum in a country ("show the cheapest flight to X").
- `airline_check` — questions about a specific airline ("does Ryanair fly from Poland to X") — factual answer.
- `chat` — help/off-topic.

Rule: "show flights" = all, "cheapest" = one, "what's cheap" = ranking.

## Key decisions / gotchas

- **Wizz without times** — show date only (do not insert 00:00).
- **"From Poland" fan-out** = `COUNTRY_TO_CODES["Polska"]` (12 airports), budget `CALL_BUDGET=24`
  calls, priority of main airports (WAW, KRK, GDN, WRO, KTW, POZ), Wizz concurrency 3;
  when truncated append "part of the airports was not checked (query limit)".
- **429 = degrade, not bypass** — Wizz throws `WizzUnavailable`; the answer says
  "no data from X right now", not "doesn't fly".
- **Country registry** = 148 codes/41 countries (auto-discovered from live data + manual additions).
  Empty routes stay in the registry ("no flights" instead of "unknown country").
- **Memory and alerts per chat_id** (multiple users); alerts of all chats in the loop.
- **Allowlist** `ALLOWED` — owner always; new user → owner notification.
- **Sorting:** list_flights by date; cheapest_anywhere by price.
- **HTML**: `parse_mode="HTML"` only when the reply has `<a href=`;
  text outside `<a>` is escaped; `&`→`&amp;` in href.
- **Links**: Ryanair `trip/flights/select?...` (HTTP 302, parameters preserved);
  Wizz `wizzair.com/pl-pl/booking/select/{DEP}/{ARR}/{DATE}` (HTTP 200).

## Operations

- Start/stop/status: `bash start.sh|stop.sh|status.sh` (watchdog `run_bot.sh`).
- Changing `.env` → `stop.sh` + `start.sh` (NO rebuild; restart reads env at startup).
- Adding a country/airport: add it to `DESTINATIONS` + `COUNTRY` in `config.py`
  (`COUNTRY_TO_CODES` recalculates itself), an alias in `_COUNTRY_ALIASES` and a
  genitive form in `_COUNTRY_GENITIVE` (main.py), restart.
- Verification after changes: `status.sh` → process alive, `bot.log` without `Traceback`.

## Security

- Never commit secrets. No secret values in logs/reports.
- No new pip dependencies without justification.
