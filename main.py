#!/usr/bin/env python3
"""flightbot/main.py — Telegram bot (aiogram 3, long polling) + alerts + chat.

Commands (only for TELEGRAM_CHAT_ID):
  /start, /pomoc            — command list
  /sprawdz <ARR> [dni]      — cheapest flight WRO→ARR (any IATA code)
  /najtaniej [dni]          — ranking of cheapest destinations
  /alert <ARR> [cena]       — create an alert (threshold or new-lowest mode)
  /alerty                   — list active alerts
  /usun <id>                — deactivate an alert
  /teraz                    — run one check round immediately
  /zapytaj <tekst>          — natural-language query (DeepSeek)
  /status                   — version, destinations, provider response time

Any NON-command message (without "/") is interpreted by DeepSeek and answered
with real prices from the provider.

In the background: monitoring loop (asyncio), no APScheduler. Interval from
CHECK_INTERVAL_MINUTES (default 360 min = 6 h).

Security: the token, chat_id and DeepSeek key are NEVER logged.
Logs: bot.log.
"""
import asyncio
import html as htmlmod
import logging
import os
import time
import unicodedata
from datetime import date, timedelta

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

import alerts
import chat
import config
import ryanair
import storage
import wizz

# ---- logging ----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(config.LOG_PATH),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("flightbot")

bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
dp = Dispatcher()

CHECK_INTERVAL_MINUTES = int(os.getenv("CHECK_INTERVAL_MINUTES", "360"))

# "From <country>" fan-out — call budget and airport priority.
MAIN_PL_AIRPORTS = ["WAW", "KRK", "GDN", "WRO", "KTW", "POZ"]
_PRIORITY = {c: i for i, c in enumerate(MAIN_PL_AIRPORTS)}
CALL_BUDGET = 24
WIZZ_CONCURRENCY = 3
FANOUT_THROTTLE = 0.5

HELP_TEXT = (
    "🤖 Flight bot: Ryanair + Wizz Air from Wrocław (WRO) around Europe.\n\n"
    "Commands:\n"
    "• /sprawdz [DEP] ARR [dni] — cheapest flight (e.g. /sprawdz BGY, "
    "/sprawdz VLC KRK 60)\n"
    "• /najtaniej [dni] — ranking of cheapest destinations\n"
    "• /alert <code> [price] — create an alert (e.g. /alert VLC 100, "
    "or without a price = new-lowest mode)\n"
    "• /alerty — list active alerts\n"
    "• /usun <id> — deactivate an alert\n"
    "• /teraz — check alerts immediately\n"
    "• /zapytaj <question> — ask in natural language (e.g. 'what's cheap to Spain?')\n"
    "• /status — bot status\n"
    "• /pomoc — this help\n\n"
    "You can also just type a question without a command — I'll answer with real prices."
)

# strong reference to the monitoring-loop task (so it isn't GC'd)
_monitor_task: asyncio.Task | None = None


def is_allowed(message: Message) -> bool:
    return message.chat.id in config.ALLOWED


_reported_new_users: set[int] = set()


async def _deny_access(event: Message) -> None:
    """Deny access: reply + log + owner notification (once per chat)."""
    await event.answer("Access denied")
    user = event.from_user
    first = (user.first_name or "") if user else ""
    username = (user.username or "") if user else ""
    note = (f"🔒 New user is requesting access: chat_id={event.chat.id}, "
            f"name={first}, @{username}")
    logger.info("%s", note)
    owner = config.TELEGRAM_CHAT_ID
    if owner and event.chat.id != int(owner) and event.chat.id not in _reported_new_users:
        _reported_new_users.add(event.chat.id)
        try:
            await event.bot.send_message(chat_id=int(owner), text=note)
        except Exception as exc:  # noqa: BLE001
            logger.warning("owner notification: %s", type(exc).__name__)


class AccessMiddleware(BaseMiddleware):
    """Central access control — only chats in config.ALLOWED pass through."""

    async def __call__(self, handler, event: Message, data: dict):
        if event.chat.id in config.ALLOWED:
            return await handler(event, data)
        await _deny_access(event)
        return


# Central access control (instead of per-handler checks).
dp.message.middleware(AccessMiddleware())


def parse_days(raw: str | None) -> int:
    """None/invalid -> DEFAULT_DAYS; a valid number 1..365."""
    if raw:
        try:
            n = int(raw)
            if 1 <= n <= 365:
                return n
        except ValueError:
            pass
    return config.DEFAULT_DAYS


def parse_price(raw: str) -> float | None:
    """'100' / '100,5' -> float > 0; otherwise None."""
    try:
        value = float(raw.replace(",", "."))
    except ValueError:
        return None
    return value if value > 0 else None


def _code(raw) -> str | None:
    """3 uppercase letters = IATA code; otherwise None."""
    s = str(raw or "").strip().upper()
    return s if len(s) == 3 and s.isalpha() else None


def _norm(s: str) -> str:
    """No diacritics, lowercase, trimmed."""
    return "".join(
        c for c in unicodedata.normalize("NFD", s)
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


# country aliases (normalized keys) -> canonical PL name
_COUNTRY_ALIASES = {
    "poland": "Polska", "polska": "Polska",
    "spain": "Hiszpania", "hiszpania": "Hiszpania",
    "italy": "Włochy", "wlochy": "Włochy", "italia": "Włochy",
    "portugal": "Portugalia", "portugalia": "Portugalia",
    "greece": "Grecja", "grecja": "Grecja",
    "uk": "Wielka Brytania", "great britain": "Wielka Brytania",
    "wielka brytania": "Wielka Brytania", "anglia": "Wielka Brytania",
    "england": "Wielka Brytania", "londyn": "Wielka Brytania",
    "ireland": "Irlandia", "irlandia": "Irlandia",
    "belgium": "Belgia", "belgia": "Belgia",
    "netherlands": "Holandia", "holandia": "Holandia", "holland": "Holandia",
    "malta": "Malta",
    "bulgaria": "Bułgaria",
    "chorwacja": "Chorwacja", "croatia": "Chorwacja",
    "czarnogora": "Czarnogóra", "montenegro": "Czarnogóra",
    "szwecja": "Szwecja", "sweden": "Szwecja",
    "norwegia": "Norwegia", "norway": "Norwegia",
    "austria": "Austria",
    "cypr": "Cypr", "cyprus": "Cypr",
    "czechy": "Czechy", "czechia": "Czechy", "czech republic": "Czechy",
    "dania": "Dania", "denmark": "Dania",
    "egipt": "Egipt", "egypt": "Egipt",
    "estonia": "Estonia",
    "finlandia": "Finlandia", "finland": "Finlandia",
    "francja": "Francja", "france": "Francja",
    "islandia": "Islandia", "iceland": "Islandia",
    "izrael": "Izrael", "israel": "Izrael",
    "jordania": "Jordania", "jordan": "Jordania",
    "litwa": "Litwa", "lithuania": "Litwa",
    "luksemburg": "Luksemburg", "luxembourg": "Luksemburg",
    "lotwa": "Łotwa", "latvia": "Łotwa",
    "rumunia": "Rumunia", "romania": "Rumunia",
    "serbia": "Serbia",
    "slowacja": "Słowacja", "slovakia": "Słowacja",
    "slowenia": "Słowenia", "slovenia": "Słowenia",
    "szwajcaria": "Szwajcaria", "switzerland": "Szwajcaria",
    "turcja": "Turcja", "turkey": "Turcja",
    "wegry": "Węgry", "hungary": "Węgry",
    "bosnia": "Bośnia i Hercegowina", "bosnia i hercegowina": "Bośnia i Hercegowina",
    "macedonia": "Macedonia Północna", "macedonia polnocna": "Macedonia Północna",
    "maroko": "Maroko", "morocco": "Maroko",
}


def _canonical_country(raw) -> str | None:
    """Canonical country name (PL) for the given phrase; None if not found."""
    if not raw:
        return None
    s = _norm(str(raw))
    for name in config.COUNTRY_TO_CODES:
        if _norm(name) == s:
            return name
    target = _COUNTRY_ALIASES.get(s)
    if target and target in config.COUNTRY_TO_CODES:
        return target
    return None


def codes_for_country(raw) -> set[str] | None:
    """Set of IATA codes for a country (from COUNTRY_TO_CODES).
    None = no country given (all destinations); empty set = unknown country."""
    if not raw:
        return None
    name = _canonical_country(raw)
    return set(config.COUNTRY_TO_CODES[name]) if name else set()


def supported_countries() -> str:
    return ", ".join(sorted(config.COUNTRY_TO_CODES))


# Country-name declension after "to" (cosmetic; Polish grammar data).
_COUNTRY_GENITIVE = {
    "Polska": "Polski", "Hiszpania": "Hiszpanii", "Włochy": "Włoch",
    "Portugalia": "Portugalii", "Grecja": "Grecji", "Belgia": "Belgii",
    "Bułgaria": "Bułgarii", "Irlandia": "Irlandii", "Holandia": "Holandii",
    "Wielka Brytania": "Wielkiej Brytanii", "Malta": "Malty",
    "Chorwacja": "Chorwacji", "Czarnogóra": "Czarnogóry",
    "Szwecja": "Szwecji", "Norwegia": "Norwegii",
    "Austria": "Austrii", "Cypr": "Cypru", "Czechy": "Czech",
    "Dania": "Danii", "Egipt": "Egiptu", "Estonia": "Estonii",
    "Finlandia": "Finlandii", "Francja": "Francji", "Islandia": "Islandii",
    "Izrael": "Izraela", "Jordania": "Jordanii", "Litwa": "Litwy",
    "Luksemburg": "Luksemburga", "Łotwa": "Łotwy", "Rumunia": "Rumunii",
    "Serbia": "Serbii", "Słowacja": "Słowacji", "Słowenia": "Słowenii",
    "Szwajcaria": "Szwajcarii", "Turcja": "Turcji", "Węgry": "Węgier",
    "Albania": "Albanii", "Niemcy": "Niemiec",
    "Bośnia i Hercegowina": "Bośni i Hercegowiny",
    "Macedonia Północna": "Macedonii Północnej", "Maroko": "Maroka",
}


def country_to(country: str) -> str:
    """'Polska' -> 'Polski' (genitive after 'to')."""
    return _COUNTRY_GENITIVE.get(country, country)


def _fare_line(f: dict, name: str, country: str = "", rank: int | None = None,
               show_departure: bool = False) -> str:
    """HTML ranking row: '1. VLC Valencia (Hiszpania) — 77,35 zł (30.09) · Ryanair · 🔗 book'.
    show_departure=True shows the departure airport (airport fan-out)."""
    parts = []
    if rank is not None:
        parts.append(f"{rank}.")
    label = f"{f['departure']}→{f['arrival']} {name}" if show_departure else f"{f['arrival']} {name}"
    parts.append(label)
    if country:
        parts.append(f"({country})")
    parts.append(f"— {alerts.fmt_price(f['price'], f.get('currency'))} ("
                 f"{alerts.fmt_datetime(f['date'], f.get('dep_time'), f.get('arr_time'))})")
    base = htmlmod.escape(" ".join(parts))
    line = f"{base} · {f.get('airline', config.AIRLINE)}"
    link = wizz.offer_link_html(f)
    if link:
        line += f" · {link}"
    return line


def _route_offers_html(offers: list[dict]) -> str:
    """HTML result of a route (Ryanair+Wizz): one row per offer.
    E.g. 'WRO→EIN: Wizz Air 519 zł (03.09) · 🔗 book'."""
    lines = []
    for o in offers:
        base = htmlmod.escape(
            f"{o['departure']}→{o['arrival']}: {o.get('airline', '')} "
            f"{alerts.fmt_price(o['price'], o.get('currency'))} "
            f"({alerts.fmt_datetime(o['date'], o.get('dep_time'), o.get('arr_time'))})"
        )
        line = base
        link = wizz.offer_link_html(o)
        if link:
            line += f" · {link}"
        lines.append(line)
    return "\n".join(lines)


def _flight_line(f: dict, highlight: bool = False) -> str:
    """Row of a flight list. highlight=True → ⭐ + bold (a <a> link works inside <b>)."""
    base = htmlmod.escape(
        f"• {alerts.fmt_datetime(f['date'], f.get('dep_time'), f.get('arr_time'))}"
        f" — {alerts.fmt_price(f['price'], f.get('currency'))} · {f.get('airline', config.AIRLINE)}"
    )
    link = wizz.offer_link_html(f)
    line = base + (f" · {link}" if link else "")
    if highlight:
        return f"⭐ <b>{line}</b>"
    return line


def _resolve_window(date_from, date_to, today_iso: str) -> tuple[str, str]:
    """Date validation: date_from not earlier than today, range max 365 days.
    Invalid/missing dates -> default 90 days."""
    today = date.fromisoformat(today_iso)
    try:
        d1 = date.fromisoformat(str(date_from)) if date_from else None
        d2 = date.fromisoformat(str(date_to)) if date_to else None
    except ValueError:
        d1 = d2 = None
    if d1 is None or d2 is None:
        return today.isoformat(), (today + timedelta(days=config.DEFAULT_DAYS)).isoformat()
    if d1 < today:
        d1 = today
    if d2 < d1:
        d2 = d1
    if (d2 - d1).days > 365:
        d2 = d1 + timedelta(days=365)
    return d1.isoformat(), d2.isoformat()


async def safe_provider(fn, *args, **kwargs):
    """Calls a provider inside try/except; returns (result, time_s) or (None, time_s)."""
    t0 = time.perf_counter()
    try:
        result = await fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 — catch everything, no secrets
        logger.warning("provider error: %s", type(exc).__name__)
        return None, time.perf_counter() - t0
    return result, time.perf_counter() - t0


def _order_airports(codes: list[str]) -> list[str]:
    """Main airports first (the rest after them) — budget covers the most reliable first."""
    return sorted(codes, key=lambda c: (_PRIORITY.get(c, 99), c))


def _departure_codes(parsed: dict) -> list[str]:
    """Departure airport codes: country (fan-out) or a specific airport; default WRO."""
    dep_country = _canonical_country(parsed.get("departure_country"))
    if dep_country and dep_country in config.COUNTRY_TO_CODES:
        codes = _order_airports(config.COUNTRY_TO_CODES[dep_country])
        # "anywhere" target from a country → main airports (fewer calls)
        if dep_country == "Polska" and not parsed.get("country") \
                and not _code(parsed.get("arrival")):
            codes = [c for c in codes if c in MAIN_PL_AIRPORTS]
        return codes
    c = _code(parsed.get("departure"))
    return [c] if c else [config.DEFAULT_DEPARTURE]


async def fanout(departures: list[str], dest_codes: set[str] | None,
                 airline: str | None, date_from: str, date_to: str):
    """Fan-out across departure airports (departure as a country).
    airline: None = both airlines, "Ryanair"/"Wizz Air" = only one.
    Returns (results, partial, checked_deps) — partial=True when the budget is
    exhausted, checked_deps = airports actually queried."""
    budget = {"left": CALL_BUDGET}
    truncated = False
    results: list[dict] = []
    checked: set[str] = set()
    errored: set[str] = set()

    # Ryanair: 1 call per airport (covers all destinations)
    if airline is None or airline == "Ryanair":
        candidates = list(departures)
        truncated = truncated or len(candidates) > budget["left"]
        picked = candidates[:budget["left"]]
        budget["left"] -= len(picked)
        checked.update(picked)
        gathered = await asyncio.gather(
            *[ryanair.get_all(d, date_from, date_to, destinations=dest_codes)
              for d in picked],
            return_exceptions=True,
        )
        for x in gathered:
            if isinstance(x, Exception):
                errored.add("Ryanair")
                logger.warning("fan-out Ryanair: %s", type(x).__name__)
            else:
                results.extend(x)

    # Wizz: 1 call per (airport, destination) — when dest_codes are specific
    if airline is None or airline == "Wizz Air":
        if dest_codes:
            candidates = [(dep, a) for dep in departures for a in sorted(dest_codes)]
        elif "WRO" in departures:
            candidates = sorted(wizz.WIZZ_ROUTES)
        else:
            candidates = []
        truncated = truncated or len(candidates) > budget["left"]
        pairs = candidates[:budget["left"]]
        budget["left"] -= len(pairs)
        checked.update(d for (d, _) in pairs)

        sem = asyncio.Semaphore(WIZZ_CONCURRENCY)

        async def _one(pair):
            async with sem:
                await asyncio.sleep(FANOUT_THROTTLE)
                return await wizz.get_cheapest(pair[0], pair[1], date_from, date_to)

        gathered = await asyncio.gather(*[_one(p) for p in pairs], return_exceptions=True)
        for x in gathered:
            if isinstance(x, Exception):
                errored.add("Wizz Air")
                logger.warning("fan-out Wizz: %s", type(x).__name__)
            else:
                results.extend(x)

    results.sort(key=lambda f: f["price"])
    return results, truncated, checked, errored


async def _airline_check_answer(parsed: dict, dep_codes: list[str],
                                today_iso: str) -> str:
    """Factual answer for 'does <airline> fly from <country> to <target>'."""
    airline = parsed.get("airline")
    if airline not in ("Ryanair", "Wizz Air"):
        return "Give an airline: Ryanair or Wizz Air (e.g. 'does Ryanair fly to Spain?')."
    country_raw = parsed.get("country")
    codes = codes_for_country(country_raw)
    if country_raw and not codes:
        return f"I don't know the country '{country_raw}'. I support: {supported_countries()}."
    arr = _code(parsed.get("arrival"))
    if arr:
        codes = {arr}
    d1, d2 = _resolve_window(parsed.get("date_from"), parsed.get("date_to"), today_iso)

    results, partial, checked, errored = await fanout(dep_codes, codes, airline, d1, d2)
    from_label = _canonical_country(parsed.get("departure_country")) or dep_codes[0]
    from_gen = country_to(from_label)
    target_label = _canonical_country(country_raw)
    if target_label:
        target = f"{config.flag_emoji(target_label)} {country_to(target_label)}"
    else:
        target = arr or "everywhere"

    if not results:
        if airline in errored:
            # do not pretend "doesn't fly" — the airline API did not respond
            msg = (f"No data from {airline} right now (API unavailable / rate-limit) "
                   f"for {from_gen} → {target}.")
        else:
            msg = (f"{airline} does not fly from {from_gen} to {target} in this period "
                   f"({d1}..{d2}).")
        if partial:
            msg += "\n⚠️ Part of the window/airports was not checked (query limit)."
        other = "Ryanair" if airline == "Wizz Air" else "Wizz Air"
        res2, _, _, _ = await fanout(dep_codes, codes, other, d1, d2)
        if res2:
            b = res2[0]
            msg += (f"\n💡 {other}: {b['departure']}→{b['arrival']} "
                    f"{alerts.fmt_price(b['price'], b.get('currency'))} "
                    f"({alerts.fmt_datetime(b['date'], b.get('dep_time'), b.get('arr_time'))}).")
        return msg

    lines = [f"✈️ {airline} from {from_gen} to {target} ({d1}..{d2}):"]
    for f in results[:8]:
        lines.append(f"• {f['departure']}→{f['arrival']}: {alerts.fmt_price(f['price'], f.get('currency'))} "
                     f"({alerts.fmt_datetime(f['date'], f.get('dep_time'), f.get('arr_time'))})")
    found = {f["departure"] for f in results}
    empty = [c for c in checked if c not in found]  # only actually checked
    if empty:
        lines.append("No routes: " + ", ".join(empty[:8]) + ("…" if len(empty) > 8 else "") + ".")
    unchecked = [c for c in dep_codes if c not in checked]
    if unchecked:
        lines.append("Not checked: " + ", ".join(unchecked[:8]) + ".")
    if partial:
        lines.append("⚠️ Part of the window was not checked (query limit).")
    return "\n".join(lines)


async def _destinations_answer(parsed: dict, dep: str) -> str:
    """'Where does X fly from Y' — map of country → airports. Ryanair: full sweep; Wizz: known routes."""
    airline = parsed.get("airline")
    if airline not in ("Ryanair", "Wizz Air"):
        airline = None  # both
    blocks: list[str] = []

    if airline in (None, "Ryanair"):
        try:
            fares = await ryanair.get_all(dep)  # all destinations (no filter)
        except Exception as exc:  # noqa: BLE001
            logger.warning("destinations Ryanair %s: %s", dep, type(exc).__name__)
            fares = []
        if fares:
            grouped: dict[str, list[tuple[str, str]]] = {}
            for f in fares:
                code = f["arrival"]
                ctry = config.COUNTRY.get(code) or f.get("country") or "?"
                name = config.DESTINATIONS.get(code, f.get("arrival_name", code))
                grouped.setdefault(ctry, []).append((code, name))
            lines = [f"✈️ Ryanair from {dep}:"]
            for ctry in sorted(grouped):
                items = ", ".join(f"{c} ({n})" for c, n in sorted(grouped[ctry]))
                lines.append(f"{config.flag_emoji(ctry)} {ctry}: {items}")
            blocks.append("\n".join(lines))
        else:
            blocks.append(f"No route data for Ryanair from {dep}.")

    if airline in (None, "Wizz Air"):
        routes = sorted((a for (d, a) in wizz.WIZZ_ROUTES if d == dep))
        if routes:
            items = ", ".join(f"{a} ({config.DESTINATIONS.get(a, a)})" for a in routes)
            blocks.append(f"✈️ Wizz Air from {dep} (known routes, incomplete list):\n{items}")
        else:
            blocks.append(f"No route data for Wizz Air from {dep}.")

    return "\n\n".join(blocks)


async def _ranking_for(parsed: dict, dep_codes: list[str], multi: bool,
                       airline: str | None, d1: str, d2: str,
                       codes: set[str] | None) -> list[dict]:
    """Ranking (1 cheapest per destination) — shared by cheapest_anywhere
    and cheapest_single."""
    if not multi and not airline:
        return await wizz.get_ranking_with_wizz(dep_codes[0], d1, d2, codes)
    ranking, _, _, _ = await fanout(dep_codes, codes, airline, d1, d2)
    return ranking


async def answer_query(query: str, today_iso: str,
                       history: list[dict] | None = None) -> str:
    """Interprets the query via DeepSeek (with conversation memory)
    and answers with real prices."""
    parsed = await chat.interpret(query, today_iso, history_messages=history)
    intent = parsed.get("intent", "chat")
    arr = _code(parsed.get("arrival"))

    # LLM can be inconsistent: cheapest_route/list_flights with arrival=null and country=<country>.
    # The target is a country → redirect to the country path (cheapest_anywhere).
    if intent == "cheapest_route" and not arr and parsed.get("country"):
        intent = "cheapest_anywhere"
    if intent == "list_flights" and not arr and parsed.get("country"):
        intent = "cheapest_anywhere"
    # cheapest_single for a specific airport = the same result as cheapest_route.
    if intent == "cheapest_single" and arr:
        intent = "cheapest_route"

    airline = parsed.get("airline")
    if airline not in ("Ryanair", "Wizz Air"):
        airline = None
    dep_codes = _departure_codes(parsed)
    multi = len(dep_codes) > 1
    dep = dep_codes[0]

    if intent == "cheapest_route":
        if not arr:
            return "I couldn't understand that — try /sprawdz <code>."
        d1, d2 = _resolve_window(parsed.get("date_from"), parsed.get("date_to"), today_iso)
        if not multi and not airline:
            fares = await wizz.search_route(dep, arr, d1, d2)
        else:
            fares, _, _, _ = await fanout(dep_codes, {arr}, airline, d1, d2)
        if not fares:
            return f"No flights found for {dep}→{arr} in this period."
        return _route_offers_html(fares)

    if intent == "list_flights":
        if multi:
            return ("The full-flight list works for a single departure airport — "
                    "e.g. 'all flights from WRO to ALC'.")
        if not arr:
            return "Give a specific airport, e.g. 'list all flights to VLC'."
        d1, d2 = _resolve_window(parsed.get("date_from"), parsed.get("date_to"), today_iso)
        flights: list[dict] = []
        try:
            flights += await ryanair.get_flights(dep, arr, d1, d2)
        except Exception as exc:  # noqa: BLE001
            logger.warning("get_flights Ryanair %s->%s: %s", dep, arr, type(exc).__name__)
        try:
            flights += await wizz.get_flights(dep, arr, d1, d2)
        except Exception as exc:  # noqa: BLE001
            logger.warning("get_flights Wizz %s->%s: %s", dep, arr, type(exc).__name__)
        flights.sort(key=lambda f: (f["date"], f["price"]))
        if not flights:
            return f"No flights found for {dep}→{arr} in this period."
        min_price = min(f["price"] for f in flights)
        cap = 20
        lines = [htmlmod.escape(f"✈️ {dep}→{arr} ({d1}..{d2}):"),
                 htmlmod.escape("⭐ = cheapest in this period")]
        for f in flights[:cap]:
            lines.append(_flight_line(f, highlight=(f["price"] == min_price)))
        if len(flights) > cap:
            lines.append(f"… and {len(flights) - cap} more.")
        return "\n".join(lines)

    if intent == "destinations":
        if multi:
            return ("This map works for a single departure airport — "
                    "e.g. 'where does Ryanair fly from WRO'.")
        return await _destinations_answer(parsed, dep)

    if intent == "airline_check":
        return await _airline_check_answer(parsed, dep_codes, today_iso)

    if intent == "cheapest_single":
        country_raw = parsed.get("country")
        codes = codes_for_country(country_raw)
        if country_raw and not codes:
            return (f"I don't know the country '{country_raw}'. "
                    f"I support: {supported_countries()}.")
        d1, d2 = _resolve_window(parsed.get("date_from"), parsed.get("date_to"), today_iso)
        ranking = await _ranking_for(parsed, dep_codes, multi, airline, d1, d2, codes)
        if not ranking:
            return "No flights found in this period."
        best = ranking[0]  # global minimum (ranking sorted by price)
        country_label = _canonical_country(country_raw) or str(country_raw)
        from_label = _canonical_country(parsed.get("departure_country")) or dep
        name = config.DESTINATIONS.get(best["arrival"], best.get("arrival_name", ""))
        ctry = config.COUNTRY.get(best["arrival"], "")
        header = (f"🎯 Cheapest from {country_to(from_label)} to "
                  f"{country_to(country_label)} ({d1}..{d2}):")
        return (header + "\n" +
                _fare_line(best, name, ctry, show_departure=multi))

    if intent == "cheapest_anywhere":
        country_raw = parsed.get("country")
        codes = codes_for_country(country_raw)
        if country_raw and not codes:
            return (f"I don't know the country '{country_raw}'. "
                    f"I support: {supported_countries()}.")
        d1, d2 = _resolve_window(parsed.get("date_from"), parsed.get("date_to"), today_iso)
        truncated = False
        if not multi and not airline:
            ranking = await wizz.get_ranking_with_wizz(dep, d1, d2, codes)
        else:
            ranking, truncated, _, _ = await fanout(dep_codes, codes, airline, d1, d2)
        if not ranking:
            return "No flights found in this period."
        country_label = _canonical_country(country_raw) or str(country_raw)
        from_label = _canonical_country(parsed.get("departure_country")) or dep
        header = f"✈️ Cheapest flights from {country_to(from_label)}"
        if country_label:
            header += f" to {config.flag_emoji(country_label)} {country_to(country_label)}"
        header += (f" ({d1}..{d2}) — 1 cheapest per destination airport "
                   f"(this is NOT all flights):")
        lines = [htmlmod.escape(header)]
        for i, f in enumerate(ranking[:8], 1):
            name = config.DESTINATIONS.get(f["arrival"], f.get("arrival_name", ""))
            ctry = config.COUNTRY.get(f["arrival"], "")
            lines.append(_fare_line(f, name, ctry, rank=i, show_departure=multi))
        if truncated:
            lines.append("⚠️ Part of the airports was not checked (query limit).")
        lines.append(htmlmod.escape(
            "💡 Want all dates to one city? Write e.g. «show flights to Valencia»."))
        return "\n".join(lines)

    return "I can do: what's cheap to X, cheapest anywhere, X next month."


async def _answer_with_provider(message: Message, query: str) -> None:
    chat_id = str(message.chat.id)
    await message.answer("🤔 Thinking...")
    try:
        hist = chat.get_history(chat_id)
        reply = await answer_query(query, date.today().isoformat(), history=hist)
    except Exception as exc:  # noqa: BLE001
        logger.warning("answer_query error: %s", type(exc).__name__)
        reply = "I couldn't understand that — try /sprawdz <code>."
    # remember the exchange (only for an authorized chat_id — the catch-all guarantees it)
    chat.remember(chat_id, query, reply)
    # HTML only when the reply contains a link; otherwise plain (fallback <code> without parsing)
    pm = "HTML" if "<a href=" in reply else None
    await message.answer(reply, parse_mode=pm)


# ---- commands ----
@dp.message(Command("start", "pomoc"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT)


def _parse_sprawdz(parts: list[str]):
    """/sprawdz [DEP] ARR [dni] -> (dep, arr_raw, days_raw)."""
    dep = config.DEFAULT_DEPARTURE
    arr = None
    days_raw = None
    if not parts:
        return dep, arr, days_raw
    if len(parts) == 1:
        arr = parts[0]
    elif len(parts) == 2:
        if parts[1].isdigit():
            arr, days_raw = parts[0], parts[1]
        else:
            dep, arr = parts[0], parts[1]
    else:
        dep, arr, days_raw = parts[0], parts[1], parts[2]
    return dep, arr, days_raw


@dp.message(Command("sprawdz"))
async def cmd_sprawdz(message: Message, command: CommandObject) -> None:
    parts = (command.args or "").split()
    if not parts:
        await message.answer("Usage: /sprawdz [DEP] ARR [dni], e.g. /sprawdz VLC KRK 60")
        return
    dep, arr_raw, days_raw = _parse_sprawdz(parts)
    arrival = _code(arr_raw)
    dep = _code(dep) or config.DEFAULT_DEPARTURE
    if not arrival:
        await message.answer("Give a 3-letter airport code, e.g. /sprawdz BGY")
        return
    days = parse_days(days_raw)
    d1 = date.today().isoformat()
    d2 = (date.today() + timedelta(days=days)).isoformat()

    fares, _ = await safe_provider(wizz.search_route, dep, arrival, d1, d2)
    if fares is None:
        await message.answer("Couldn't fetch prices, try again in a moment.")
        return
    if not fares:
        await message.answer(
            f"No flights found for {dep}→{arrival} in a {days}-day window."
        )
        return
    await message.answer(_route_offers_html(fares), parse_mode="HTML")


@dp.message(Command("najtaniej"))
async def cmd_najtaniej(message: Message, command: CommandObject) -> None:
    days = parse_days((command.args or "").strip() or None)
    d1 = date.today().isoformat()
    d2 = (date.today() + timedelta(days=days)).isoformat()

    ranking, _ = await safe_provider(
        wizz.get_ranking_with_wizz, config.DEFAULT_DEPARTURE, d1, d2,
        set(config.DESTINATIONS),
    )
    if ranking is None:
        await message.answer("Couldn't fetch prices, try again in a moment.")
        return
    if not ranking:
        await message.answer("No results in this window.")
        return
    lines = [htmlmod.escape(f"✈️ Cheapest {config.DEFAULT_DEPARTURE}→Europe ({days} days):")]
    for i, f in enumerate(ranking[:8], 1):
        name = config.DESTINATIONS.get(f["arrival"], f.get("arrival_name", ""))
        ctry = config.COUNTRY.get(f["arrival"], "")
        lines.append(_fare_line(f, name, ctry, rank=i))
    await message.answer("\n".join(lines), parse_mode="HTML")


@dp.message(Command("status"))
async def cmd_status(message: Message) -> None:
    _, dt = await safe_provider(
        ryanair.get_all, config.DEFAULT_DEPARTURE, None, None,
        set(config.DESTINATIONS),
    )
    prov = f"{dt:.2f} s" if dt is not None else "no response"
    await message.answer(
        f"🤖 flightbot v{config.BOT_VERSION}\n"
        f"Destinations: {len(config.DESTINATIONS)} "
        f"({len(set(config.COUNTRY.values()))} countries)\n"
        f"Provider response time: {prov}"
    )


# ---- alerts ----
@dp.message(Command("alert"))
async def cmd_alert(message: Message, command: CommandObject) -> None:
    parts = (command.args or "").split()
    if not parts:
        await message.answer("Usage: /alert <code> [price], e.g. /alert VLC 100")
        return
    arrival = parts[0].upper()
    if arrival not in config.DESTINATIONS:
        await message.answer(
            "I don't know this destination. Available: " + ", ".join(config.DESTINATIONS)
        )
        return

    threshold = None
    if len(parts) >= 2:
        threshold = parse_price(parts[1])
        if threshold is None:
            await message.answer("Price must be a number > 0, e.g. /alert VLC 100")
            return

    # current lowest price (needed for the no-threshold mode)
    fares, _ = await safe_provider(ryanair.get_cheapest,
                                   config.DEFAULT_DEPARTURE, arrival)
    if fares is None:
        await message.answer("Couldn't fetch prices, try again in a moment.")
        return
    current = fares[0] if fares else None

    if threshold is not None:
        alert_id = storage.add_alert(str(message.chat.id),
                                     config.DEFAULT_DEPARTURE, arrival,
                                     threshold_pln=threshold)
        desc = f"threshold {alerts.fmt_price(threshold)}"
    else:
        baseline = current["price"] if current else None
        alert_id = storage.add_alert(str(message.chat.id),
                                     config.DEFAULT_DEPARTURE, arrival,
                                     baseline_pln=baseline)
        desc = "new-lowest mode"

    if current:
        await message.answer(
            f"✅ Alert #{alert_id}: {config.DEFAULT_DEPARTURE}→{arrival}, {desc}. "
            f"Currently: {alerts.fmt_price(current['price'], current.get('currency'))} ({current['date']})."
        )
    else:
        await message.answer(
            f"✅ Alert #{alert_id}: {config.DEFAULT_DEPARTURE}→{arrival}, {desc}. "
            "No prices in the window."
        )


@dp.message(Command("alerty"))
async def cmd_alerty(message: Message) -> None:
    rows = storage.list_alerts(str(message.chat.id))
    if not rows:
        await message.answer("No active alerts. Create one: /alert VLC 100")
        return
    lines = ["📋 Your alerts:"]
    for r in rows:
        mode = (f"threshold {alerts.fmt_price(r['threshold_pln'])}"
                if r["threshold_pln"] is not None else "new-lowest")
        last = (alerts.fmt_price(r["last_notified_price"])
                if r["last_notified_price"] is not None else "—")
        lines.append(f"#{r['id']} {r['departure']}→{r['arrival']} | {mode} | last notification: {last}")
    await message.answer("\n".join(lines[:10]))


@dp.message(Command("usun"))
async def cmd_usun(message: Message, command: CommandObject) -> None:
    parts = (command.args or "").split()
    if not parts:
        await message.answer("Usage: /usun <id>")
        return
    try:
        alert_id = int(parts[0])
    except ValueError:
        await message.answer("Give the alert number, e.g. /usun 3")
        return
    if storage.deactivate_alert(alert_id, str(message.chat.id)):
        await message.answer(f"🗑 Alert #{alert_id} deactivated.")
    else:
        await message.answer(f"No active alert #{alert_id} found.")


@dp.message(Command("teraz"))
async def cmd_teraz(message: Message) -> None:
    await message.answer("🔎 Running alert checks...")
    try:
        sent = await alerts.check_all_alerts(bot)
    except Exception as exc:  # noqa: BLE001
        logger.warning("round error /teraz: %s", type(exc).__name__)
        await message.answer("Error while checking, try again in a moment.")
        return
    if sent:
        summary = "; ".join(f"{s['route']} {alerts.fmt_price(s['price'], s.get('currency'))}"
                            for s in sent)
        await message.answer(f"✅ Sent {len(sent)} notifications: {summary}")
    else:
        await message.answer(
            "Round finished: no alerts below threshold / no new lows."
        )


# ---- conversation (DeepSeek) ----
@dp.message(Command("zapytaj"))
async def cmd_zapytaj(message: Message, command: CommandObject) -> None:
    text = (command.args or "").strip()
    if not text:
        await message.answer("Usage: /zapytaj <question>")
        return
    await _answer_with_provider(message, text)


@dp.message()
async def on_any_message(message: Message) -> None:
    """Any NON-command message -> interpretation by DeepSeek."""
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return  # commands are handled by their own handlers
    await _answer_with_provider(message, text)


# ---- monitoring loop (no APScheduler) ----
async def monitor_loop() -> None:
    logger.info("monitoring loop started (interval %d min, "
                "first round in %d min)", CHECK_INTERVAL_MINUTES,
                CHECK_INTERVAL_MINUTES)
    while True:
        await asyncio.sleep(CHECK_INTERVAL_MINUTES * 60)
        try:
            sent = await alerts.check_all_alerts(bot)
            logger.info("monitoring round: %d notifications", len(sent))
        except Exception as exc:  # noqa: BLE001
            logger.warning("monitoring round error: %s", type(exc).__name__)


# ---- start ----
async def main() -> None:
    global _monitor_task
    if not config.TELEGRAM_BOT_TOKEN:
        logger.error("missing TELEGRAM_BOT_TOKEN — the bot will not start")
        return
    if not config.TELEGRAM_CHAT_ID:
        logger.error("missing TELEGRAM_CHAT_ID — nobody will have access")
    storage.init_db()
    _monitor_task = asyncio.create_task(monitor_loop())
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
