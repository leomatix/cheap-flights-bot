#!/usr/bin/env python3
"""flightbot/alerts.py — price-alert checking logic.

check_all_alerts(bot) runs one round: for each active alert it fetches the
lowest price (records it in price_history) and possibly sends a Telegram
notification (to the alert's chat). One alert failing does not kill the round.

Modes:
- with a threshold (threshold_pln): notify when price <= threshold AND
  (last_notified_price IS NULL OR price < last_notified_price).
- without a threshold (baseline_pln): notify when price < baseline; then baseline = price.
"""
import html as htmlmod
import logging
from datetime import datetime, timezone

import config
import storage
import wizz

logger = logging.getLogger("flightbot.alerts")


def _notify_text(base: str, offer: dict) -> str:
    """HTML notification body: base + · <airline> · 🔗 book (link per airline)."""
    text = f"{htmlmod.escape(base)} · {offer.get('airline', config.AIRLINE)}"
    link = wizz.offer_link_html(offer)
    if link:
        text += f" · {link}"
    return text


_CURRENCY_SYMBOL = {
    "PLN": "zł", "EUR": "€", "GBP": "£", "USD": "$", "CHF": "CHF",
    "CZK": "Kč", "DKK": "kr", "NOK": "kr", "SEK": "kr", "HUF": "Ft",
    "RON": "lei", "BGN": "лв", "ISK": "kr", "TRY": "₺", "ILS": "₪",
    "MAD": "MAD", "EGP": "EGP", "JOD": "JOD",
}


def fmt_price(value: float, currency: str | None = "PLN") -> str:
    """77.0 -> '77 zł'; 77.35 -> '77,35 zł'. Currency-aware symbol.

    Falls back to the raw ISO code when the symbol is unknown."""
    code = (currency or "PLN").upper()
    symbol = _CURRENCY_SYMBOL.get(code, code)
    if abs(value - round(value)) < 0.005:
        return f"{round(value)} {symbol}"
    return f"{value:.2f} {symbol}".replace(".", ",")


def fmt_date(iso_date: str) -> str:
    """'2026-09-30' -> '30.09'."""
    try:
        return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%d.%m")
    except ValueError:
        return iso_date


def fmt_datetime(iso_date: str, dep_time: str | None, arr_time: str | None) -> str:
    """'30.09, 06:30→09:15' or just '30.09' when there are no times."""
    d = fmt_date(iso_date)
    if dep_time and arr_time:
        return f"{d}, {dep_time}→{arr_time}"
    return d


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


async def _fetch_price(departure: str, arrival: str) -> dict | None:
    """Cheapest offer on the route (Ryanair + Wizz), or None when there is none."""
    fares = await wizz.search_route(departure, arrival)
    if not fares:
        return None
    return fares[0]  # sorted by price — [0] = cheapest


async def _check_one(bot, alert) -> dict | None:
    """Checks a single alert; returns a dict of the sent notification or None."""
    departure = alert["departure"]
    arrival = alert["arrival"]
    alert_id = alert["id"]

    price = await _fetch_price(departure, arrival)
    if price is None:
        logger.info("alert #%s: no prices %s->%s", alert_id, departure, arrival)
        return None

    storage.add_history(departure, arrival, price["date"], price["price"])

    threshold = alert["threshold_pln"]
    baseline = alert["baseline_pln"]
    last_notified = alert["last_notified_price"]
    now = _now_utc()

    text = None
    if threshold is not None:
        below = price["price"] <= threshold
        new_low = last_notified is None or price["price"] < last_notified
        if below and new_low:
            dt = fmt_datetime(price["date"], price.get("dep_time"),
                              price.get("arr_time"))
            text = _notify_text(
                f"🔔 {departure}→{arrival}: {fmt_price(price['price'], price.get('currency'))} "
                f"({dt}) — below threshold {fmt_price(threshold)} (alert #{alert_id})",
                price)
            storage.update_alert_state(alert_id,
                                       last_notified_price=price["price"],
                                       last_notified_at=now)
    else:
        if baseline is not None and price["price"] < baseline:
            dt = fmt_datetime(price["date"], price.get("dep_time"),
                              price.get("arr_time"))
            text = _notify_text(
                f"🔔 New lowest {departure}→{arrival}: "
                f"{fmt_price(price['price'], price.get('currency'))} ({dt}) (alert #{alert_id})",
                price)
            storage.update_alert_state(alert_id, baseline_pln=price["price"])

    if text is None:
        return None

    await bot.send_message(chat_id=alert["chat_id"], text=text, parse_mode="HTML")
    logger.info("alert #%s: sent notification %s->%s %.2f %s",
                alert_id, departure, arrival, price["price"],
                price.get("currency", "PLN"))
    return {"alert_id": alert_id, "route": f"{departure}->{arrival}",
            "price": price["price"], "currency": price.get("currency", "PLN"),
            "date": price["date"]}


async def check_all_alerts(bot) -> list[dict]:
    """One round of checks across all active alerts.

    Returns a list of sent notifications (dicts). A single alert's error is
    logged and skipped — it does not stop the round.
    """
    alerts = storage.list_alerts(None)  # all chats (multiple users)
    logger.info("round: %d active alert(s)", len(alerts))
    notifications: list[dict] = []
    for alert in alerts:
        try:
            sent = await _check_one(bot, alert)
            if sent:
                notifications.append(sent)
        except Exception as exc:  # noqa: BLE001
            logger.warning("alert error #%s: %s", alert["id"], type(exc).__name__)
            continue
    return notifications
