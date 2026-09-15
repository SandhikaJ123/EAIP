"""Extracted per-bar market hooks and symbol-classification helpers.

Both the original engines (CryptoEngine, ForexEngine) and CompositeEngine
call these same functions. Zero duplication — one source of truth.

Also hosts symbol -> market detection helpers shared by ``runner.py`` and
``composite.py``: ``_MARKET_PATTERNS``, ``_detect_market``,
``_is_china_futures``, ``_detect_submarket``. Keep regex tables here so the
truncated-duplicate routing bug (bare ``RB2410`` getting routed to
GlobalFutures because composite.py used a suffix-only check) cannot recur.
"""

from __future__ import annotations

import re
from typing import Dict, List

import pandas as pd

from backtest.models import Position


# ── Symbol -> market classification (shared by runner.py + composite.py) ──

_MARKET_PATTERNS = [
    (re.compile(r"^\d{6}\.(SZ|SH|BJ)$", re.I), "a_share"),
    (re.compile(r"^(51|15|56)\d{4}\.(SZ|SH)$", re.I), "a_share"),
    (re.compile(r"^[A-Z]+\.US$", re.I), "us_equity"),
    (re.compile(r"^\d{3,5}\.HK$", re.I), "hk_equity"),
    # India NSE equity: RELIANCE.NS, INFY.NS, SBIN.NS
    (re.compile(r"^[A-Z0-9&-]+\.NS$", re.I), "india_equity"),
    # India BSE equity: 500325.BO, INFY.BO, RELIANCE.BO
    (re.compile(r"^[A-Z0-9&-]+\.BO$", re.I), "india_equity"),
    # India NSE Futures: NIFTY24JUNFUT, BANKNIFTY24AUGFUT, FINNIFTY24SEPFUT
    (re.compile(r"^(NIFTY|BANKNIFTY|FINNIFTY)\d{2}[A-Z]{3}FUT$", re.I), "india_futures"),
    # India NSE Options: NIFTY24JUN22000CE, BANKNIFTY24AUG48000PE
    (re.compile(r"^(NIFTY|BANKNIFTY|FINNIFTY)\d{2}[A-Z]{3}\d+(CE|PE)$", re.I), "india_options"),
    # India Stock Futures: RELIANCE24JUNFUT, SBIN24JULFUT
    (re.compile(r"^[A-Z]+\d{2}[A-Z]{3}FUT$", re.I), "india_futures"),
    # India Stock Options: RELIANCE24JUN2500CE
    (re.compile(r"^[A-Z]+\d{2}[A-Z]{3}\d+(CE|PE)$", re.I), "india_options"),
    # MCX Commodities: GOLDM24JUN, CRUDEOIL24JUL, SILVERM24AUG
    (re.compile(r"^(GOLD|GOLDM|GOLDPETAL|SILVER|SILVERM|SILVERMIC|CRUDEOIL|NATURALGAS|COPPER|ZINC|LEAD|ALUMINIUM|NICKEL|COTTON)(\d{2}[A-Z]{3})?$", re.I), "mcx_commodity"),
    (re.compile(r"^[A-Z]+-USDT$", re.I), "crypto"),
    (re.compile(r"^[A-Z]+/USDT$", re.I), "crypto"),
    # China futures: product+delivery.exchange (e.g. IF2406.CFFEX, rb2410.SHFE)
    (re.compile(r"^[A-Za-z]{1,2}\d{3,4}\.(ZCE|DCE|SHFE|INE|CFFEX|GFEX)$", re.I), "futures"),
    # Global futures: product+month-code (e.g. ESZ4, CLF25, GCM2025)
    (re.compile(r"^[A-Z]{2,4}[FGHJKMNQUVXZ]\d{1,2}$", re.I), "futures"),
    # Global futures: product+YYMM (e.g. CL2412, ES2503)
    (re.compile(r"^[A-Z]{2,4}\d{4}$", re.I), "futures"),
    # Global futures: bare product code with exchange (e.g. ES.CME)
    (re.compile(r"^[A-Z]{2,4}\.(CME|CBOT|NYMEX|COMEX|ICE|EUREX)$", re.I), "futures"),
    # Forex pairs: XXX/YYY or XXXXXX.FX
    (re.compile(r"^[A-Z]{3}/[A-Z]{3}$"), "forex"),
    (re.compile(r"^[A-Z]{6}\.FX$"), "forex"),
]

_CHINA_EXCHANGES = {"CFFEX", "SHFE", "DCE", "ZCE", "INE", "GFEX"}

# Known Chinese-futures product codes — used as a heuristic when a symbol
# lacks an exchange suffix (e.g. bare ``RB2410``, ``IF2406``). Without this
# table composite.py was misrouting such bare codes to GlobalFutures.
# Stored lowercase; ``_is_china_futures`` lowercases the extracted product
# before lookup so callers can pass any case (``RB2410`` and ``rb2410``
# both resolve correctly).
_CN_FUTURES_PRODUCTS = {
    "if", "ic", "ih", "im", "t", "tf", "ts", "tl",
    "au", "ag", "cu", "al", "zn", "pb", "ni", "sn", "ss",
    "rb", "hc", "i", "j", "jm",
    "sc", "fu", "lu", "bu", "nr",
    "c", "cs", "m", "y", "a", "p", "jd", "lh",
    "cf", "sr", "ta", "ma", "ap", "rm", "oi",
    "pp", "l", "v", "eg", "eb", "pf", "sa", "fg", "ur",
    "si", "lc",
}

# ── Indian market constants ──

# Indian equity exchanges
_INDIA_EQUITY_EXCHANGES = {"NS", "BO"}  # NSE, BSE

# NSE F&O index products (lot sizes in _INDIA_FNO_SPECS)
_INDIA_INDEX_PRODUCTS = {"NIFTY", "BANKNIFTY", "FINNIFTY"}

# MCX commodity products with lot sizes and tick sizes
_MCX_PRODUCTS = {
    "gold": {"lot_size": 1, "unit": "kg", "tick": 1.0},
    "goldm": {"lot_size": 0.1, "unit": "kg", "tick": 1.0},
    "goldpetal": {"lot_size": 0.001, "unit": "kg", "tick": 1.0},
    "silver": {"lot_size": 30, "unit": "kg", "tick": 1.0},
    "silverm": {"lot_size": 5, "unit": "kg", "tick": 1.0},
    "silvermic": {"lot_size": 1, "unit": "kg", "tick": 1.0},
    "crudeoil": {"lot_size": 100, "unit": "bbl", "tick": 1.0},
    "naturalgas": {"lot_size": 1250, "unit": "mmBtu", "tick": 0.1},
    "copper": {"lot_size": 2500, "unit": "kg", "tick": 0.05},
    "zinc": {"lot_size": 5000, "unit": "kg", "tick": 0.05},
    "lead": {"lot_size": 5000, "unit": "kg", "tick": 0.05},
    "aluminium": {"lot_size": 5000, "unit": "kg", "tick": 0.05},
    "nickel": {"lot_size": 1500, "unit": "kg", "tick": 0.1},
    "cotton": {"lot_size": 25, "unit": "bales", "tick": 10.0},
}

# NSE F&O specifications
_INDIA_FNO_SPECS = {
    "NIFTY": {"lot_size": 50, "tick": 0.05, "expiry_day": "thursday"},
    "BANKNIFTY": {"lot_size": 25, "tick": 0.05, "expiry_day": "wednesday"},
    "FINNIFTY": {"lot_size": 40, "tick": 0.05, "expiry_day": "tuesday"},
}


def _is_india_equity(code: str) -> bool:
    """Check if symbol is an Indian equity (NSE or BSE).

    Args:
        code: Symbol string (e.g., RELIANCE.NS, 500325.BO).

    Returns:
        True if it's an Indian equity symbol.
    """
    upper = code.upper()
    return upper.endswith(".NS") or upper.endswith(".BO")


def _is_india_fno(code: str) -> bool:
    """Check if symbol is an Indian F&O contract.

    Recognises:
      - Index futures: NIFTY24JUNFUT, BANKNIFTY24AUGFUT
      - Index options: NIFTY24JUN22000CE, BANKNIFTY24AUG48000PE
      - Stock futures: RELIANCE24JUNFUT
      - Stock options: RELIANCE24JUN2500CE

    Args:
        code: Symbol string.

    Returns:
        True if it looks like an NSE F&O contract.
    """
    upper = code.upper()
    # Index futures/options
    for idx in _INDIA_INDEX_PRODUCTS:
        if upper.startswith(idx):
            return True
    # Stock F&O: pattern like RELIANCE24JUNFUT or RELIANCE24JUN2500CE
    if re.match(r"^[A-Z]+\d{2}[A-Z]{3}(FUT|\d+(CE|PE))$", upper):
        return True
    return False


def _is_mcx_commodity(code: str) -> bool:
    """Check if symbol is an MCX commodity contract.

    Args:
        code: Symbol string (e.g., GOLDM24JUN, CRUDEOIL24JUL).

    Returns:
        True if it's an MCX commodity symbol.
    """
    upper = code.upper()
    for product in _MCX_PRODUCTS.keys():
        if upper.startswith(product.upper()):
            return True
    return False


def _get_india_fno_spec(code: str) -> dict:
    """Get F&O specifications for an Indian index derivative.

    Args:
        code: Symbol string.

    Returns:
        Dict with lot_size, tick, expiry_day; or defaults for stock F&O.
    """
    upper = code.upper()
    for idx, spec in _INDIA_FNO_SPECS.items():
        if upper.startswith(idx):
            return spec
    # Default for stock F&O
    return {"lot_size": 1, "tick": 0.05, "expiry_day": "thursday"}


def _get_mcx_spec(code: str) -> dict:
    """Get MCX commodity specifications.

    Args:
        code: Symbol string.

    Returns:
        Dict with lot_size, unit, tick; or defaults.
    """
    upper = code.upper()
    # Sort by product name length descending to match "goldm" before "gold"
    for product in sorted(_MCX_PRODUCTS.keys(), key=len, reverse=True):
        if upper.startswith(product.upper()):
            return _MCX_PRODUCTS[product]
    return {"lot_size": 1, "unit": "unit", "tick": 1.0}


def _detect_market(code: str) -> str:
    """Infer market type from symbol format.

    Args:
        code: Ticker / symbol string.

    Returns:
        Market type (a_share/us_equity/hk_equity/crypto/futures/forex);
        unknown defaults to ``a_share``.
    """
    for pattern, market in _MARKET_PATTERNS:
        if pattern.match(code):
            return market
    return "a_share"


def _is_china_futures(code: str) -> bool:
    """Check whether a futures code belongs to a Chinese exchange.

    Recognises two forms:
      1. ``<product><delivery>.<exchange>`` where exchange is one of
         CFFEX/SHFE/DCE/ZCE/INE/GFEX (e.g. ``IF2406.CFFEX``, ``rb2410.SHFE``).
      2. Bare ``<product><delivery>`` with no exchange suffix — matched
         against ``_CN_FUTURES_PRODUCTS`` (e.g. ``RB2410`` -> True).

    Args:
        code: Symbol string.

    Returns:
        True if it looks like a Chinese futures contract.
    """
    parts = code.upper().split(".")
    if len(parts) == 2:
        # Has an exchange suffix — trust it. CN exchange = True, anything
        # else = False. Without this guard the product-code heuristic below
        # would misclassify global futures whose product letters happen to
        # collide with a CN product (e.g. ``M2412.CBOT`` — US soybean meal).
        return parts[1] in _CHINA_EXCHANGES
    # Bare code (no exchange suffix): fall back to product-code heuristic.
    m = re.match(r"([A-Za-z]+)\d+", parts[0])
    if m:
        product = m.group(1).lower()
        if product in _CN_FUTURES_PRODUCTS:
            return True
    return False


def _detect_submarket(codes: List[str]) -> str:
    """Detect US vs HK from symbol suffixes.

    Args:
        codes: Instrument codes.

    Returns:
        ``"hk"`` if any code ends with ``.HK``, else ``"us"``.
    """
    for code in codes:
        if code.upper().endswith(".HK"):
            return "hk"
    return "us"

# ── Crypto: OKX tiered maintenance margin table (simplified) ──

_TIER_TABLE = [
    (100_000, 0.004),
    (500_000, 0.006),
    (1_000_000, 0.01),
    (5_000_000, 0.02),
    (10_000_000, 0.05),
    (float("inf"), 0.10),
]

FUNDING_HOURS = {0, 8, 16}


def _maintenance_rate(notional_usd: float) -> float:
    """Look up tiered maintenance margin rate."""
    for tier_max, rate in _TIER_TABLE:
        if notional_usd <= tier_max:
            return rate
    return _TIER_TABLE[-1][1]


def calc_crypto_funding_fee(
    symbol: str,
    bar: pd.Series,
    timestamp: pd.Timestamp,
    positions: Dict[str, Position],
    funding_rate: float,
    applied_set: set,
    daily_done_set: set,
) -> float:
    """Calculate crypto funding fee for one symbol.

    Args:
        symbol: Instrument code.
        bar: Current bar data.
        timestamp: Bar timestamp.
        positions: Shared positions dict.
        funding_rate: Fixed rate per settlement.
        applied_set: (symbol, date, hour) dedup set — mutated.
        daily_done_set: (symbol, date) dedup set — mutated.

    Returns:
        Fee amount (positive = longs pay, negative = longs receive).
    """
    if not hasattr(timestamp, "date"):
        return 0.0

    current_date = timestamp.date()
    hour = timestamp.hour if hasattr(timestamp, "hour") else 0

    if hour in FUNDING_HOURS:
        key = (symbol, current_date, hour)
        if key in applied_set:
            return 0.0
        applied_set.add(key)
    else:
        day_key = (symbol, current_date)
        if day_key in daily_done_set:
            return 0.0
        daily_done_set.add(day_key)

    pos = positions.get(symbol)
    if pos is None:
        return 0.0

    mark_price = float(bar.get("close", pos.entry_price))
    notional = pos.size * mark_price
    return notional * funding_rate * pos.direction


def check_crypto_liquidation(
    symbol: str,
    bar: pd.Series,
    positions: Dict[str, Position],
) -> bool:
    """Check if a crypto position should be liquidated.

    Args:
        symbol: Instrument code.
        bar: Current bar data.
        positions: Shared positions dict.

    Returns:
        True if liquidation should be triggered.
        Does NOT execute the liquidation -- caller handles that.
    """
    pos = positions.get(symbol)
    if pos is None or pos.leverage <= 1.0:
        return False

    mark_price = float(bar.get("close", pos.entry_price))
    margin = pos.size * pos.entry_price / pos.leverage
    unrealized = pos.direction * pos.size * (mark_price - pos.entry_price)

    notional = pos.size * mark_price
    maint_rate = _maintenance_rate(notional)
    maint_margin = notional * maint_rate

    return (margin + unrealized) <= maint_margin


# ── Forex: swap tables ──

_SWAP_LONG: dict[str, float] = {
    "EUR/USD": -6.5, "GBP/USD": -3.0, "USD/JPY": 8.0, "USD/CHF": 4.0,
    "AUD/USD": -2.0, "USD/CAD": 2.0, "NZD/USD": -1.5,
}
_SWAP_SHORT: dict[str, float] = {
    "EUR/USD": 3.5, "GBP/USD": -1.0, "USD/JPY": -12.0, "USD/CHF": -8.0,
    "AUD/USD": -1.0, "USD/CAD": -5.0, "NZD/USD": -2.0,
}


def _normalize_symbol(symbol: str) -> str:
    """Normalize forex symbol to 'XXX/YYY' format."""
    s = symbol.replace(".FX", "").replace(".", "").strip()
    if "/" in s:
        return s.upper()
    if len(s) == 6:
        return f"{s[:3]}/{s[3:]}".upper()
    return s.upper()


def calc_forex_swap(
    symbol: str,
    timestamp: pd.Timestamp,
    positions: Dict[str, Position],
    lot_size: float,
    last_swap_dates: dict,
) -> float:
    """Calculate forex swap for one symbol.

    Args:
        symbol: Forex pair.
        timestamp: Bar timestamp.
        positions: Shared positions dict.
        lot_size: Standard lot size (e.g. 100_000).
        last_swap_dates: Per-symbol date tracking dict -- mutated.

    Returns:
        Swap amount (positive = credit, negative = debit).
    """
    if not hasattr(timestamp, "date"):
        return 0.0

    current_date = timestamp.date()
    if last_swap_dates.get(symbol) == current_date:
        return 0.0
    last_swap_dates[symbol] = current_date

    pos = positions.get(symbol)
    if pos is None:
        return 0.0

    pair = _normalize_symbol(symbol)
    lots = pos.size / lot_size

    if pos.direction == 1:
        swap_per_lot = _SWAP_LONG.get(pair, -1.0)
    else:
        swap_per_lot = _SWAP_SHORT.get(pair, -1.0)

    # Wednesday = triple swap (covers Sat+Sun)
    multiplier = 3.0 if timestamp.weekday() == 2 else 1.0
    return lots * swap_per_lot * multiplier
