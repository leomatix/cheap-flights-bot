#!/usr/bin/env python3
"""flightbot/wizz.py — Wizz Air provider (unofficial API, farechart).

Source: POST https://be.wizzair.com/{ver}/Api/asset/farechart (no key).
Facts established during reconnaissance (#13, #14):
  - version: 29.29.0 (changes — update when the API changes)
  - dayInterval: 3..10 (10 = max; above 400 DayIntervalMustBeLessOrEqualTo10)
  - coverage: ~2*dayInterval+1 days around the date (interval=10 → ~21 days)
  - prices carry currencyCode (price.amount + price.currencyCode), date without times, priceType "noData" = no flight
  - on 429: do not fight it — return [] and log "Wizz rate-limited" (no secrets)

Wizz routes from WRO confirmed empirically (farechart returns prices): EIN, LTN, DTM.
"""
import asyncio
import html as htmlmod
import logging
from datetime import date, timedelta

import httpx

import config
import ryanair

logger = logging.getLogger("flightbot.wizz")

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
VERSION = "29.29.0"
FARECHART_URL = f"https://be.wizzair.com/{VERSION}/Api/asset/farechart"
THROTTLE = 0.7  # seconds between farechart calls


class WizzUnavailable(Exception):
    """Wizz API did not respond (429/HTTP error/network) — a signal for fan-out
    so it does not pretend "does not fly" but "no data right now"."""
    pass

# Wizz routes from WRO that return prices (checked with farechart).
WIZZ_ROUTES = {("WRO", "EIN"), ("WRO", "LTN"), ("WRO", "DTM")}


def build_wizz_url(dep: str, arr: str, date_iso: str) -> str:
    """Wizz search deep-link (verified: HTTP 200, route/date preserved)."""
    return f"https://wizzair.com/pl-pl/booking/select-flight/{dep}/{arr}/{date_iso}"


def booking_link_html(dep: str, arr: str, date_iso: str | None) -> str:
    """Clickable Wizz link (HTML <a>); '' when there is no date."""
    if not date_iso:
        return ""
    url = htmlmod.escape(build_wizz_url(dep, arr, date_iso))
    return f'<a href="{url}">🔗 book</a>'


def offer_link_html(offer: dict) -> str:
    """Booking link by the offer's airline (Wizz Air / Ryanair)."""
    if offer.get("airline") == "Wizz Air":
        return booking_link_html(offer["departure"], offer["arrival"], offer.get("date"))
    return ryanair.booking_link_html(offer["departure"], offer["arrival"], offer.get("date"))


def _centers(date_from: str, date_to: str):
    """Farechart call centers covering the window with the minimum number of queries."""
    d1 = date.fromisoformat(date_from)
    d2 = date.fromisoformat(date_to)
    n = (d2 - d1).days + 1
    interval = min(10, max(3, (n + 1) // 2))
    step = 2 * interval  # coverage 2*interval+1; step 2*interval = slight overlap
    centers, c = [], d1
    while c <= d2:
        centers.append(c.isoformat())
        c += timedelta(days=step)
    return centers, interval


async def _farechart(dep: str, arr: str, date_iso: str, interval: int) -> list[dict]:
    """Single farechart call; returns days with prices (priceType='price')."""
    payload = {
        "flightList": [{"departureStation": dep, "arrivalStation": arr, "date": date_iso}],
        "dayInterval": interval,
        "adultCount": 1, "childCount": 0, "infantCount": 0,
        "isRescueFare": False, "wdc": True,
    }
    try:
        async with httpx.AsyncClient(
            headers={"User-Agent": UA, "Accept": "application/json"}, timeout=25
        ) as client:
            resp = await client.post(FARECHART_URL, json=payload)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Wizz farechart error %s->%s: %s", dep, arr, type(exc).__name__)
        raise WizzUnavailable(type(exc).__name__) from exc
    if resp.status_code == 429:
        logger.warning("Wizz rate-limited (429) %s->%s", dep, arr)
        raise WizzUnavailable("rate-limited")
    if resp.status_code != 200:
        logger.warning("Wizz farechart %s->%s: HTTP %d", dep, arr, resp.status_code)
        raise WizzUnavailable(f"HTTP {resp.status_code}")
    data = resp.json()

    results = []
    for f in data.get("outboundFlights", []) or []:
        # The API can be inconsistent: for a non-existent route it returns flights
        # from a DIFFERENT airport (e.g. KRK->ATH returns KTW->ATH). Trust the
        # fields in the response.
        if f.get("departureStation") != dep or f.get("arrivalStation") != arr:
            continue
        if f.get("priceType") != "price":
            continue  # noData / no flight
        p = f.get("price") or {}
        amount = p.get("amount")
        if not amount:
            continue
        code = f.get("arrivalStation", arr)
        results.append({
            "departure": f.get("departureStation", dep),
            "arrival": code,
            "arrival_name": config.DESTINATIONS.get(code, ""),
            "country": config.COUNTRY.get(code, ""),
            "price": float(amount),
            "currency": (p.get("currencyCode") or "PLN").upper(),
            "date": (f.get("date") or "")[:10],
            "dep_time": None,
            "arr_time": None,
            "flight_number": None,
            "airline": "Wizz Air",
        })
    return results


async def get_cheapest(dep: str, arr: str,
                       date_from: str | None = None,
                       date_to: str | None = None) -> list[dict]:
    """Cheapest Wizz flight on the route in the date window (0 or 1 element)."""
    if not date_from or not date_to:
        date_from, date_to = ryanair.default_window()
    centers, interval = _centers(date_from, date_to)
    best = None
    for i, center in enumerate(centers):
        if i:
            await asyncio.sleep(THROTTLE)
        fares = await _farechart(dep, arr, center, interval)
        for f in fares:
            if date_from <= f["date"] <= date_to:
                if best is None or f["price"] < best["price"]:
                    best = f
    return [best] if best else []


async def get_flights(dep: str, arr: str,
                      date_from: str | None = None,
                      date_to: str | None = None) -> list[dict]:
    """ALL dates with prices on the route in the window (farechart per date), sorted by date.
    No times (farechart gives dates only)."""
    if not date_from or not date_to:
        date_from, date_to = ryanair.default_window()
    centers, interval = _centers(date_from, date_to)
    results: list[dict] = []
    for i, center in enumerate(centers):
        if i:
            await asyncio.sleep(THROTTLE)
        fares = await _farechart(dep, arr, center, interval)
        for f in fares:
            if date_from <= f["date"] <= date_to:
                results.append(f)
    results.sort(key=lambda f: f["date"])
    return results


async def get_ranking_with_wizz(dep: str, date_from: str, date_to: str,
                                codes: set[str] | None = None) -> list[dict]:
    """Ranking: Ryanair (1 call, base) + Wizz for WIZZ_ROUTES matching
    the filter. Wizz errors/429 never break the query — we return Ryanair."""
    base = await ryanair.get_all(dep, date_from, date_to, destinations=codes)

    routes = [(d, a) for (d, a) in WIZZ_ROUTES
              if d == dep and (codes is None or a in codes)]
    if not routes:
        return base

    gathered = await asyncio.gather(
        *[get_cheapest(dep, a, date_from, date_to) for (d, a) in routes],
        return_exceptions=True,
    )
    wizz_results = []
    for r in gathered:
        if isinstance(r, Exception):
            logger.warning("Wizz ranking error: %s", type(r).__name__)
            continue
        wizz_results.extend(r)

    merged = base + wizz_results
    merged.sort(key=lambda f: f["price"])
    return merged


async def search_route(dep: str, arr: str,
                       date_from: str | None = None,
                       date_to: str | None = None) -> list[dict]:
    """Merged Ryanair + Wizz for a single route, sorted by price.
    One provider's error/429 does not kill the other."""
    if not date_from or not date_to:
        date_from, date_to = ryanair.default_window()
    results: list[dict] = []
    try:
        results.extend(await ryanair.get_cheapest(dep, arr, date_from, date_to))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Ryanair in search_route %s->%s: %s", dep, arr, type(exc).__name__)
    try:
        results.extend(await get_cheapest(dep, arr, date_from, date_to))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Wizz in search_route %s->%s: %s", dep, arr, type(exc).__name__)
    results.sort(key=lambda f: f["price"])
    return results
