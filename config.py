#!/usr/bin/env python3
"""flightbot/config.py — configuration and secrets.

Secrets are read from os.environ (the container injects them as environment
variables). Additionally, for convenience, we load .env if it exists
(dotenv never overrides existing environment variables).
These values are NEVER logged.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# Directory containing this file — the base for all relative paths.
BASE_DIR = Path(__file__).resolve().parent

# Explicit .env loading, override=False (os.environ takes precedence).
# The parent directory is tried first, then the local one — the key will be
# found regardless of where the user placed the .env file.
load_dotenv(BASE_DIR.parent / ".env", override=False)
load_dotenv(BASE_DIR / ".env", override=False)

# Secrets (read-only; do not log these values).
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID") or os.getenv("CHAT_ID")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")

# Allowlist: comma-separated list of chat_id (empty = owner only).
ALLOWED_CHAT_IDS = os.getenv("ALLOWED_CHAT_IDS", "")


def _parse_allowed() -> set[int]:
    """Owner is ALWAYS in the set; int (negative group IDs work correctly)."""
    ids: set[int] = set()
    if TELEGRAM_CHAT_ID:
        try:
            ids.add(int(str(TELEGRAM_CHAT_ID).strip()))
        except ValueError:
            pass  # invalid owner ID — nobody gets in anyway
    for part in str(ALLOWED_CHAT_IDS).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            continue
    return ids


ALLOWED = _parse_allowed()

# Working constants.
DEFAULT_DEPARTURE = "WRO"
DEFAULT_DAYS = 90
AIRLINE = "Ryanair"  # default airline label

# Destinations: IATA code -> name. (Order decides display order.)
DESTINATIONS = {
    # Albania
    "TIA": "Tirana",
    # Austria
    "SZG": "Salzburg",
    "VIE": "Wiedeń",
    # Belgium
    "CRL": "Bruksela-Charleroi",
    # Bosnia and Herzegovina
    "SJJ": "Sarajewo",
    # Bulgaria
    "BOJ": "Burgas",
    "SOF": "Sofia",
    "VAR": "Warna",
    # Croatia
    "DBV": "Dubrownik",
    "PUY": "Pula",
    "RJK": "Rijeka",
    "SPU": "Split",
    "ZAD": "Zadar",
    "ZAG": "Zagrzeb",
    # Cyprus
    "LCA": "Larnaka",
    "PFO": "Pafos",
    # Montenegro
    "TGD": "Podgorica",
    # Czech Republic
    "PRG": "Praga",
    # Denmark
    "AAR": "Aarhus",
    "BLL": "Billund",
    "CPH": "Kopenhaga",
    # Egypt
    "CAI": "Kair",
    "HBE": "Borg El Arab",
    "HRG": "Hurghada",
    "SSH": "Sharm el-Sheikh",
    # Estonia
    "TLL": "Tallin",
    # Finland
    "HEL": "Helsinki",
    "TMP": "Tampere",
    # France
    "BVA": "Paryż-Beauvais",
    "CDG": "Paryż-Charles de Gaulle",
    "LDE": "Lourdes",
    "MRS": "Marsylia",
    "TLS": "Toulouse",
    # Greece
    "ATH": "Ateny",
    "CFU": "Korfu",
    "CHQ": "Chania/Kreta",
    "JTR": "Santorini",
    "RHO": "Rodos",
    "SKG": "Saloniki",
    "ZTH": "Zakynthos",
    # Spain
    "AGP": "Malaga",
    "ALC": "Alicante",
    "BCN": "Barcelona",
    "CDT": "Castellón",
    "FUE": "Fuerteventura",
    "GRO": "Girona/Barcelona",
    "LPA": "Gran Canaria",
    "MAD": "Madryt",
    "PMI": "Palma de Mallorca",
    "SVQ": "Sewilla",
    "TFS": "Teneryfa-Południe",
    "VLC": "Valencia",
    # Netherlands
    "EIN": "Eindhoven",
    # Ireland
    "DUB": "Dublin",
    "SNN": "Shannon",
    # Iceland
    "KEF": "Reykjavik-Keflavik",
    # Israel
    "TLV": "Tel Awiw",
    # Jordan
    "AMM": "Amman",
    # Lithuania
    "KUN": "Kowno",
    "PLQ": "Połąga",
    "VNO": "Wilno",
    # Luxembourg
    "LUX": "Luksemburg",
    # North Macedonia
    "SKP": "Skopje",
    # Malta
    "MLA": "Malta",
    # Morocco
    "AGA": "Agadir",
    "CMN": "Casablanca",
    "FEZ": "Fez",
    "RAK": "Marrakesh",
    "RBA": "Rabat",
    "TNG": "Tanger",
    # Germany
    "DTM": "Dortmund",
    "FMM": "Memmingen",
    "HAM": "Hamburg",
    # Norway
    "OSL": "Oslo-Gardermoen",
    "TRF": "Oslo-Torp",
    # Poland
    "BZG": "Bydgoszcz",
    "GDN": "Gdańsk",
    "KRK": "Kraków",
    "KTW": "Katowice",
    "LCJ": "Łódź",
    "LUZ": "Lublin",
    "POZ": "Poznań",
    "RZE": "Rzeszów",
    "SZZ": "Szczecin",
    "WAW": "Warszawa-Chopin",
    "WMI": "Warszawa-Modlin",
    "WRO": "Wrocław",
    # Portugal
    "FAO": "Faro",
    "LIS": "Lizbona",
    "OPO": "Porto",
    # Romania
    "BBU": "Bukareszt-Baneasa",
    "CLJ": "Kluż-Napoka",
    "OTP": "Bukareszt-Otopeni",
    # Serbia
    "BEG": "Belgrad",
    # Switzerland
    "BSL": "Bazylea",
    "GVA": "Genewa",
    # Sweden
    "ARN": "Sztokholm-Arlanda",
    "GOT": "Göteborg",
    "MMX": "Malmö",
    "NYO": "Sztokholm-Skavsta",
    "SFT": "Skellefteå",
    "VXO": "Växjö",
    # Slovakia
    "BTS": "Bratysława",
    # Slovenia
    "LJU": "Lublana",
    # Turkey
    "AYT": "Antalya",
    "DLM": "Dalaman",
    "IST": "Stambuł",
    # United Kingdom
    "ABZ": "Aberdeen",
    "BFS": "Belfast",
    "BHX": "Birmingham",
    "BOH": "Bournemouth",
    "BRS": "Bristol",
    "EDI": "Edinburgh",
    "EMA": "East Midlands",
    "GLA": "Glasgow",
    "LBA": "Leeds Bradford",
    "LPL": "Liverpool",
    "LTN": "Londyn-Luton",
    "MAN": "Manchester",
    "NCL": "Newcastle",
    "STN": "Londyn-Stansted",
    # Hungary
    "BUD": "Budapeszt",
    # Italy
    "AHO": "Alghero",
    "AOI": "Ancona",
    "BDS": "Brindisi",
    "BGY": "Mediolan-Bergamo",
    "BLQ": "Bologna",
    "BRI": "Bari",
    "CAG": "Cagliari",
    "CIA": "Rzym-Ciampino",
    "CTA": "Catania",
    "FCO": "Rzym-Fiumicino",
    "MXP": "Mediolan-Malpensa",
    "NAP": "Neapol",
    "OLB": "Olbia",
    "PEG": "Perugia",
    "PMO": "Palermo",
    "PSA": "Pisa",
    "PSR": "Pescara",
    "REG": "Reggio Calabria",
    "RMI": "Rimini",
    "SUF": "Lamezia",
    "TPS": "Trapani-Marsala",
    "TRN": "Turyn",
    "TRS": "Trieste",
    "TSF": "Wenecja-Treviso",
    "VCE": "Wenecja",
    # Latvia
    "RIX": "Ryga",
}

# Country per IATA code (used for LLM mapping and display).
COUNTRY = {
    "AAR": "Dania",
    "ABZ": "Wielka Brytania",
    "AGA": "Maroko",
    "AGP": "Hiszpania",
    "AHO": "Włochy",
    "ALC": "Hiszpania",
    "AMM": "Jordania",
    "AOI": "Włochy",
    "ARN": "Szwecja",
    "ATH": "Grecja",
    "AYT": "Turcja",
    "BBU": "Rumunia",
    "BCN": "Hiszpania",
    "BDS": "Włochy",
    "BEG": "Serbia",
    "BFS": "Wielka Brytania",
    "BGY": "Włochy",
    "BHX": "Wielka Brytania",
    "BLL": "Dania",
    "BLQ": "Włochy",
    "BOH": "Wielka Brytania",
    "BOJ": "Bułgaria",
    "BRI": "Włochy",
    "BRS": "Wielka Brytania",
    "BSL": "Szwajcaria",
    "BTS": "Słowacja",
    "BUD": "Węgry",
    "BVA": "Francja",
    "BZG": "Polska",
    "CAG": "Włochy",
    "CAI": "Egipt",
    "CDG": "Francja",
    "CDT": "Hiszpania",
    "CFU": "Grecja",
    "CHQ": "Grecja",
    "CIA": "Włochy",
    "CLJ": "Rumunia",
    "CMN": "Maroko",
    "CPH": "Dania",
    "CRL": "Belgia",
    "CTA": "Włochy",
    "DBV": "Chorwacja",
    "DLM": "Turcja",
    "DTM": "Niemcy",
    "DUB": "Irlandia",
    "EDI": "Wielka Brytania",
    "EIN": "Holandia",
    "EMA": "Wielka Brytania",
    "FAO": "Portugalia",
    "FCO": "Włochy",
    "FEZ": "Maroko",
    "FMM": "Niemcy",
    "FUE": "Hiszpania",
    "GDN": "Polska",
    "GLA": "Wielka Brytania",
    "GOT": "Szwecja",
    "GRO": "Hiszpania",
    "GVA": "Szwajcaria",
    "HAM": "Niemcy",
    "HBE": "Egipt",
    "HEL": "Finlandia",
    "HRG": "Egipt",
    "IST": "Turcja",
    "JTR": "Grecja",
    "KEF": "Islandia",
    "KRK": "Polska",
    "KTW": "Polska",
    "KUN": "Litwa",
    "LBA": "Wielka Brytania",
    "LCA": "Cypr",
    "LCJ": "Polska",
    "LDE": "Francja",
    "LIS": "Portugalia",
    "LJU": "Słowenia",
    "LPA": "Hiszpania",
    "LPL": "Wielka Brytania",
    "LTN": "Wielka Brytania",
    "LUX": "Luksemburg",
    "LUZ": "Polska",
    "MAD": "Hiszpania",
    "MAN": "Wielka Brytania",
    "MLA": "Malta",
    "MMX": "Szwecja",
    "MRS": "Francja",
    "MXP": "Włochy",
    "NAP": "Włochy",
    "NCL": "Wielka Brytania",
    "NYO": "Szwecja",
    "OLB": "Włochy",
    "OPO": "Portugalia",
    "OSL": "Norwegia",
    "OTP": "Rumunia",
    "PEG": "Włochy",
    "PFO": "Cypr",
    "PLQ": "Litwa",
    "PMI": "Hiszpania",
    "PMO": "Włochy",
    "POZ": "Polska",
    "PRG": "Czechy",
    "PSA": "Włochy",
    "PSR": "Włochy",
    "PUY": "Chorwacja",
    "RAK": "Maroko",
    "RBA": "Maroko",
    "REG": "Włochy",
    "RHO": "Grecja",
    "RIX": "Łotwa",
    "RJK": "Chorwacja",
    "RMI": "Włochy",
    "RZE": "Polska",
    "SFT": "Szwecja",
    "SJJ": "Bośnia i Hercegowina",
    "SKG": "Grecja",
    "SKP": "Macedonia Północna",
    "SNN": "Irlandia",
    "SOF": "Bułgaria",
    "SPU": "Chorwacja",
    "SSH": "Egipt",
    "STN": "Wielka Brytania",
    "SUF": "Włochy",
    "SVQ": "Hiszpania",
    "SZG": "Austria",
    "SZZ": "Polska",
    "TFS": "Hiszpania",
    "TGD": "Czarnogóra",
    "TIA": "Albania",
    "TLL": "Estonia",
    "TLS": "Francja",
    "TLV": "Izrael",
    "TMP": "Finlandia",
    "TNG": "Maroko",
    "TPS": "Włochy",
    "TRF": "Norwegia",
    "TRN": "Włochy",
    "TRS": "Włochy",
    "TSF": "Włochy",
    "VAR": "Bułgaria",
    "VCE": "Włochy",
    "VIE": "Austria",
    "VLC": "Hiszpania",
    "VNO": "Litwa",
    "VXO": "Szwecja",
    "WAW": "Polska",
    "WMI": "Polska",
    "WRO": "Polska",
    "ZAD": "Chorwacja",
    "ZAG": "Chorwacja",
    "ZTH": "Grecja",
}

# Reverse map: country -> list of IATA codes (built from COUNTRY).
COUNTRY_TO_CODES: dict[str, list[str]] = {}
for _iata, _ctry in COUNTRY.items():
    COUNTRY_TO_CODES.setdefault(_ctry, []).append(_iata)

# ISO 3166-1 alpha-2 code per country (for flag emoji).
COUNTRY_ISO: dict[str, str] = {
    "Albania": "AL", "Austria": "AT", "Belgia": "BE", "Bośnia i Hercegowina": "BA",
    "Bułgaria": "BG", "Chorwacja": "HR", "Cypr": "CY", "Czarnogóra": "ME",
    "Czechy": "CZ", "Dania": "DK", "Egipt": "EG", "Estonia": "EE",
    "Finlandia": "FI", "Francja": "FR", "Grecja": "GR", "Hiszpania": "ES",
    "Holandia": "NL", "Irlandia": "IE", "Islandia": "IS", "Izrael": "IL",
    "Jordania": "JO", "Litwa": "LT", "Luksemburg": "LU", "Łotwa": "LV",
    "Macedonia Północna": "MK", "Malta": "MT", "Maroko": "MA", "Niemcy": "DE",
    "Norwegia": "NO", "Polska": "PL", "Portugalia": "PT", "Rumunia": "RO",
    "Serbia": "RS", "Słowacja": "SK", "Słowenia": "SI", "Szwajcaria": "CH",
    "Szwecja": "SE", "Turcja": "TR", "Węgry": "HU", "Wielka Brytania": "GB",
    "Włochy": "IT",
}


def flag_emoji(country: str) -> str:
    """Emoji flag from the ISO code (regional indicators). No ISO → "" (no crash)."""
    iso = COUNTRY_ISO.get(country)
    if not iso or len(iso) != 2:
        return ""
    return "".join(chr(0x1F1E6 + (ord(c) - ord("A"))) for c in iso.upper())

# DeepSeek (flight conversation).
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com"
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL") or "deepseek-chat"

BOT_VERSION = "0.6.0"
LOG_PATH = BASE_DIR / "bot.log"
