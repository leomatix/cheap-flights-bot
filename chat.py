#!/usr/bin/env python3
"""flightbot/chat.py — DeepSeek message interpretation.

async interpret(message_text, today_iso) -> dict
  Calls DeepSeek (chat/completions) and returns an intent:
    {"intent": "cheapest_route"|"cheapest_anywhere"|"chat",
     "departure": str|None, "arrival": str|None, "country": str|None,
     "date_from": "YYYY-MM-DD"|None, "date_to": "YYYY-MM-DD"|None}

On a missing key / HTTP error / parse error it returns
{"intent": "chat"} — it never crashes and never logs the key.
"""
import json
import logging

import httpx

import config

logger = logging.getLogger("flightbot.chat")

# Short conversation memory (v1, in-memory — reset on bot restart).
# chat_id -> list of messages {"role": "user"|"assistant", "content": str}.
HISTORY_WINDOW = 6  # last 6 messages = 3 exchanges
history: dict[str, list[dict]] = {}


def get_history(chat_id: str) -> list[dict]:
    return history.get(chat_id, [])


def remember(chat_id: str, user_text: str, assistant_text: str) -> None:
    """Appends a user+assistant exchange and trims to the HISTORY_WINDOW."""
    hist = history.setdefault(chat_id, [])
    hist.append({"role": "user", "content": user_text})
    hist.append({"role": "assistant", "content": assistant_text})
    history[chat_id] = hist[-HISTORY_WINDOW:]


def _build_system_prompt(today_iso: str) -> str:
    airports = " ".join(
        f"{code} {config.DESTINATIONS[code]} ({config.COUNTRY[code]})"
        for code in config.DESTINATIONS
    )
    return (
        "You are a translator of cheap-flight queries (Ryanair/Wizz Air). "
        "Reply ONLY with plain JSON, no markdown. "
        f"Available airports: {airports} "
        f"Today's date: {today_iso}. "
        'Return: {"intent":"cheapest_route"|"list_flights"|"cheapest_anywhere"|"cheapest_single"|"airline_check"|"destinations"|"chat",'
        '"departure":str|null,"departure_country":str|null,"arrival":str|null,'
        '"country":str|null,"airline":str|null,'
        '"date_from":"YYYY-MM-DD"|null,"date_to":"YYYY-MM-DD"|null}. '
        'Rules: departure = departure airport from the list (default "WRO"); '
        '"from Poland" → departure_country="Poland" (all airports of the country); '
        '"from X" → departure=X; arrival = a concrete code from the list or null; '
        '"to <country>" → country = destination country name — country ALWAYS means '
        'a filter on the DESTINATION/arrival side; '
        '"from Valencia to Poland" → departure="VLC", country="Poland", intent=cheapest_anywhere; '
        "RULE: when the target is a COUNTRY (arrival=null, country≠null) → "
        "ALWAYS intent=cheapest_anywhere; "
        '"to Spain" → cheapest_anywhere + country="Spain" (departure defaults to WRO); '
        '"anywhere"/"Europe"/"cheapest" → cheapest_anywhere without country; '
        '"what is cheap to X"/"cheapest"/"X next month" → cheapest_route (ONE cheapest); '
        '"show the cheapest flight to X"/"give the cheapest to X" → cheapest_single + country/arrival '
        '(ONE global cheapest in the country); '
        '"list flights to X"/"all flights to X"/"which days fly to X"/"on which days" '
        '→ list_flights (LIST of dates) + arrival + dates; '
        '"wizzair"/"wizz" → airline="Wizz Air"; "ryanair" → airline="Ryanair"; '
        'a question about a specific airline, e.g. "does Ryanair fly from Poland to Spain in October?" '
        '→ intent=airline_check + airline + departure/departure_country + country/arrival + dates; '
        '"where does X fly from Y"/"which countries and airports does X serve from Y"/"destinations X from Y" '
        '→ intent=destinations + airline + departure (default "WRO"); '
        'dates: "October" → Oct 01..Oct 31 of the current year, "next month" → ~30 days from today, '
        '"next N days" → today..today+N; no dates → null; '
        'off-topic/unclear → intent chat. '
        "If the message is a continuation (e.g. 'and in November?', 'and to Italy?', "
        "'and cheaper?'), resolve it against the previous exchange in the history — keep "
        "the previous route/country and change only what the user gave; if there is "
        "nothing to keep, take it literally."
    )


def _build_messages(message_text: str, today_iso: str,
                    history_messages: list[dict] | None = None) -> list[dict]:
    """messages = [system, *history, user]."""
    messages = [{"role": "system", "content": _build_system_prompt(today_iso)}]
    if history_messages:
        messages.extend(history_messages)
    messages.append({"role": "user", "content": message_text})
    return messages


def _parse(content: str) -> dict:
    """Extracts the first JSON object from the response (strips ```json```)."""
    content = (content or "").strip()
    if content.startswith("```"):
        lines = content.splitlines()
        content = "\n".join(
            ln for ln in lines if not ln.strip().startswith("```")
        ).strip()
    start = content.find("{")
    end = content.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return {"intent": "chat"}
    try:
        parsed = json.loads(content[start:end + 1])
    except ValueError:
        return {"intent": "chat"}
    if not isinstance(parsed, dict):
        return {"intent": "chat"}
    return parsed


async def interpret(message_text: str, today_iso: str,
                    history_messages: list[dict] | None = None) -> dict:
    if not config.DEEPSEEK_API_KEY:
        logger.warning("missing DEEPSEEK_API_KEY — intent chat")
        return {"intent": "chat"}

    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": _build_messages(message_text, today_iso, history_messages),
        "temperature": 0.0,
        "max_tokens": 300,
    }
    url = f"{config.DEEPSEEK_BASE_URL}/chat/completions"
    headers = {"Authorization": f"Bearer {config.DEEPSEEK_API_KEY}"}

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:  # noqa: BLE001 — no secrets in the log
        logger.warning("DeepSeek error: %s", type(exc).__name__)
        return {"intent": "chat"}

    return _parse(content)
