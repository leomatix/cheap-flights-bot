#!/usr/bin/env python3
"""flightbot/ryanair.py — asynchronous Ryanair price provider.

Source: unofficial, public Ryanair API (Fare Finder).
  GET https://services-api.ryanair.com/farfnd/v4/oneWayFares
  no key; returns the cheapest one-way flight per route in the date window.

Functions take ABSOLUTE dates (ISO "YYYY-MM-DD"). Default mode:
no dates = today .. today+90 days. No flights = empty list (no crash).
"""
from datetime import date, timedelta

import asyncio
import html as htmlmod
import logging

import httpx

import config

logger = logging.getLogger("flightbot.ryanair")

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
FARE_FINDER_URL = "https://services-api.ryanair.com/farfnd/v4/oneWayFares"
AVAILABILITIES_URL = ("https://www.ryanair.com/api/farfnd/v4/oneWayFares/"
                      "{dep}/{arr}/availabilities")


def _hhmm(iso_ts: str | None) -> str | None:
    """'2026-10-17T23:25:00' -> '23:25'; missing/bad format -> None."""
    if not iso_ts or len(iso_ts) < 16:
        return None
    return iso_ts[11:16]


def build_search_url(dep: str, arr: str, date_iso: str) -> str:
    """Link to the Ryanair search page for a route + date (one-way).
    Verified: HTTP 302 to the proper page with route and date preserved."""
    return (
        "https://www.ryanair.com/pl/pl/trip/flights/select"
        f"?originIata={dep}&destinationIata={arr}&dateOut={date_iso}&adults=1"
    )


def booking_link_html(dep: str, arr: str, date_iso: str | None) -> str:
    """Clickable HTML <a> link. '' when there is no date (avoid an empty href)."""
    if not date_iso:
        return ""
    url = htmlmod.escape(build_search_url(dep, arr, date_iso))
    return f'<a href="{url}">🔗 book</a>'


def default_window():
    """ISO (date_from, date_to) for the default 90-day window from today."""
    today = date.today()
    return today.isoformat(), (today + timedelta(days=90)).isoformat()


def _resolve(departure: str, date_from: str | None, date_to: str | None):
    df, dt = default_window()
    if date_from and date_to:
        df, dt = date_from, date_to
    return df, dt


async def _fetch_all(departure: str, date_from: str, date_to: str) -> list[dict]:
    """Single oneWayFares query for all destinations from 'departure'."""
    params = {
        "departureAirportIataCode": departure,
        "outboundDepartureDateFrom": date_from,
        "outboundDepartureDateTo": date_to,
        "market": "en-gb",
        "adultPaxCount": 1,
    }
    async with httpx.AsyncClient(headers={"User-Agent": UA}, timeout=30) as client:
        resp = await client.get(FARE_FINDER_URL, params=params)
        resp.raise_for_status()
        payload = resp.json()

    results = []
    for item in payload.get("fares", []) or []:
        out = item.get("outbound") or {}
        price = out.get("price") or {}
        value = price.get("value")
        if not out or value is None:
            continue  # no price/date → skip
        results.append({
            "departure": out["departureAirport"]["iataCode"],
            "arrival": out["arrivalAirport"]["iataCode"],
            "arrival_name": out["arrivalAirport"]["name"],
            "country": out["arrivalAirport"].get("countryName"),
            "price": float(value),
            "currency": (price.get("currencyCode") or "PLN").upper(),
            "date": out["departureDate"][:10],
            "dep_time": _hhmm(out.get("departureDate")),
            "arr_time": _hhmm(out.get("arrivalDate")),
            "flight_number": out.get("flightNumber"),
            "airline": config.AIRLINE,
        })
    return results


async def get_cheapest(departure: str, arrival: str,
                       date_from: str | None = None,
                       date_to: str | None = None) -> list[dict]:
    """Cheapest one-way flight on the departure→arrival route in the date window.

    No dates = today .. today+90 days. Returns a list (0 or 1 element):
    [{"price", "currency", "date", "departure", "arrival", ...}]. No flights → [].
    """
    df, dt = _resolve(departure, date_from, date_to)
    fares = await _fetch_all(departure, df, dt)
    return [f for f in fares if f["arrival"] == arrival.upper()]


async def get_all(departure: str,
                  date_from: str | None = None,
                  date_to: str | None = None,
                  destinations: set[str] | None = None) -> list[dict]:
    """All destinations in the date window, sorted ascending by price.

    No dates = today .. today+90 days. destinations (optional) — a set
    of IATA codes to filter by.
    """
    df, dt = _resolve(departure, date_from, date_to)
    fares = await _fetch_all(departure, df, dt)
    if destinations is not None:
        fares = [f for f in fares if f["arrival"] in destinations]
    return sorted(fares, key=lambda f: f["price"])


async def _get_available_dates(dep: str, arr: str,
                               date_from: str, date_to: str) -> list[str]:
    """Dates on which the route flies (availabilities endpoint — no prices)."""
    url = AVAILABILITIES_URL.format(dep=dep, arr=arr)
    params = {
        "outboundDepartureDateFrom": date_from,
        "outboundDepartureDateTo": date_to,
    }
    async with httpx.AsyncClient(headers={"User-Agent": UA}, timeout=25) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    dates = data if isinstance(data, list) else []
    return sorted(d for d in dates if date_from <= d <= date_to)


async def get_flights(dep: str, arr: str,
                      date_from: str | None = None,
                      date_to: str | None = None) -> list[dict]:
    """ALL flights on the route in the window (date, price, times), sorted by date.

    Dates from availabilities + 1 fare-finder call per date (concurrent, sem).
    """
    if not date_from or not date_to:
        date_from, date_to = default_window()
    dates = await _get_available_dates(dep, arr, date_from, date_to)
    if not dates:
        return []

    sem = asyncio.Semaphore(5)

    async def _one(d: str) -> list[dict]:
        async with sem:
            fares = await _fetch_all(dep, d, d)  # single date
            return [f for f in fares if f["arrival"] == arr.upper()]

    gathered = await asyncio.gather(*[_one(d) for d in dates], return_exceptions=True)
    results: list[dict] = []
    for x in gathered:
        if isinstance(x, Exception):
            logger.warning("get_flights %s->%s: %s", dep, arr, type(x).__name__)
        else:
            results.extend(x)
    results.sort(key=lambda f: f["date"])
    return results
