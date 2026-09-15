"""India Futures (NSE F&O) backtest engine.

Market rules:
  - T+0 trading: Can open and close positions same day
  - Trading hours: 09:15-15:30 IST (Mon-Fri)
  - Settlement: Daily mark-to-market
  - Expiry: Last Thursday of month (or previous trading day if holiday)
  - Margin: SPAN-based, typically 9-15% depending on product

Products:
  - NIFTY: Lot size 50, tick 0.05
  - BANKNIFTY: Lot size 25, tick 0.05
  - FINNIFTY: Lot size 40, tick 0.05
  - Stock futures: Lot size varies by stock

Commission structure:
  - Brokerage: Typically flat ₹20-40 per order (discount brokers)
  - STT: 0.0125% on sell side
  - Exchange transaction charges: 0.0019%
  - SEBI turnover fee: 0.0001%
  - GST: 18% on brokerage
  - Stamp duty: 0.002% on buy side
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Dict, Optional

import pandas as pd

from backtest.engines.futures_base import FuturesBaseEngine


# NSE F&O product specifications
_NSE_FNO_SPECS = {
    "NIFTY": {
        "lot_size": 50,
        "tick_size": 0.05,
        "margin_pct": 0.10,  # 10% initial margin
        "multiplier": 1.0,   # No additional multiplier (lot_size handles it)
        "expiry_day": "thursday",
    },
    "BANKNIFTY": {
        "lot_size": 25,
        "tick_size": 0.05,
        "margin_pct": 0.12,
        "multiplier": 1.0,
        "expiry_day": "wednesday",
    },
    "FINNIFTY": {
        "lot_size": 40,
        "tick_size": 0.05,
        "margin_pct": 0.11,
        "multiplier": 1.0,
        "expiry_day": "tuesday",
    },
}

# Default stock futures specification
_DEFAULT_STOCK_FUT_SPEC = {
    "lot_size": 1,
    "tick_size": 0.05,
    "margin_pct": 0.15,
    "multiplier": 1.0,
    "expiry_day": "thursday",
}


class IndiaFuturesEngine(FuturesBaseEngine):
    """India NSE Futures market engine.

    Config keys:
      - brokerage_per_order: default 20.0 (₹20 per order, discount broker)
      - stt_rate: default 0.000125 (0.0125% on sell)
      - exchange_txn: default 0.000019 (0.0019%)
      - sebi_fee: default 0.000001 (0.0001%)
      - gst_rate: default 0.18 (18% GST on brokerage)
      - stamp_duty: default 0.00002 (0.002% on buy)
      - slippage: default 0.0005 (lower than equity due to higher liquidity)
      - leverage: default 10.0 (can be adjusted based on margin)
    """

    def __init__(self, config: dict):
        # Set default leverage for futures
        config = {**config, "leverage": config.get("leverage", 10.0)}
        super().__init__(config)

        # Brokerage (flat per order for discount brokers)
        self.brokerage_per_order: float = config.get("brokerage_per_order", 20.0)

        # Statutory charges
        self.stt_rate: float = config.get("stt_rate", 0.000125)
        self.exchange_txn: float = config.get("exchange_txn", 0.000019)
        self.sebi_fee: float = config.get("sebi_fee", 0.000001)
        self.gst_rate: float = config.get("gst_rate", 0.18)
        self.stamp_duty: float = config.get("stamp_duty", 0.00002)

        # Slippage
        self.slippage_rate: float = config.get("slippage", 0.0005)

        # Cache for product specs
        self._product_cache: Dict[str, dict] = {}

    def get_contract_multiplier(self, symbol: str) -> float:
        """Get contract multiplier (effectively lot size for Indian futures).

        In India, futures are quoted per lot, and PnL = lots * lot_size * price_change.

        Args:
            symbol: Futures symbol (e.g., NIFTY24JUNFUT).

        Returns:
            Lot size as the multiplier.
        """
        spec = self._get_product_spec(symbol)
        return spec["lot_size"]

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """India futures execution rules.

        Args:
            symbol: Futures code (e.g., NIFTY24JUNFUT).
            direction: 1 (long), -1 (short), 0 (close).
            bar: Current bar data.

        Returns:
            True if the trade is allowed.
        """
        # 1. Check if contract has expired
        if self._is_expired(symbol, bar):
            return False

        # 2. Check circuit limits (index futures have market-wide circuit breakers)
        pct_chg = _calc_pct_change(bar)
        if pct_chg is not None:
            limit = 0.10  # 10% market-wide circuit breaker
            if abs(pct_chg) >= limit - 0.001:
                return False

        # 3. T+0 trading allowed - no restrictions
        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """Round to whole lots (cannot trade fractional lots)."""
        return max(int(raw_size), 0)

    def calc_commission(self, size: float, price: float, direction: int, is_open: bool) -> float:
        """India futures fee structure.

        Args:
            size: Number of lots.
            price: Execution price per unit.
            direction: 1 (buy/long), -1 (short), 0 (close).
            is_open: True if opening a position.

        Returns:
            Total transaction cost in INR.
        """
        # Get lot size for notional calculation
        # Note: For proper implementation, we'd need the symbol here
        # Using average lot size for approximation
        avg_lot_size = 50  # NIFTY lot size as proxy
        notional = size * price * avg_lot_size

        total = 0.0

        # 1. Brokerage (flat per order)
        total += self.brokerage_per_order

        # 2. GST on brokerage
        total += self.brokerage_per_order * self.gst_rate

        # 3. Exchange transaction charges
        total += notional * self.exchange_txn

        # 4. SEBI turnover fee
        total += notional * self.sebi_fee

        # 5. STT (sell-side only for futures)
        if not is_open:
            total += notional * self.stt_rate

        # 6. Stamp duty (buy-side only)
        if is_open:
            total += notional * self.stamp_duty

        return total

    def apply_slippage(self, price: float, direction: int) -> float:
        """Apply slippage based on direction."""
        return price * (1 + direction * self.slippage_rate)

    def _get_product_spec(self, symbol: str) -> dict:
        """Get product specification for the symbol.

        Args:
            symbol: Futures symbol.

        Returns:
            Dict with lot_size, tick_size, margin_pct, multiplier, expiry_day.
        """
        if symbol in self._product_cache:
            return self._product_cache[symbol]

        upper = symbol.upper()

        # Check for index futures
        for idx, spec in _NSE_FNO_SPECS.items():
            if upper.startswith(idx):
                self._product_cache[symbol] = spec
                return spec

        # Stock futures - use default
        self._product_cache[symbol] = _DEFAULT_STOCK_FUT_SPEC
        return _DEFAULT_STOCK_FUT_SPEC

    def _is_expired(self, symbol: str, bar: pd.Series) -> bool:
        """Check if the futures contract has expired.

        Args:
            symbol: Futures symbol (e.g., NIFTY24JUNFUT).
            bar: Current bar data.

        Returns:
            True if contract has expired.
        """
        expiry = _parse_expiry(symbol)
        if expiry is None:
            return False

        bar_date = _bar_date(bar)
        if bar_date is None:
            return False

        return bar_date > expiry


# ── Helpers ──


def _bar_date(bar: pd.Series) -> Optional[pd.Timestamp]:
    """Extract date from bar."""
    for col in ("trade_date", "date", "Date"):
        if col in bar.index:
            try:
                return pd.Timestamp(bar[col]).normalize()
            except Exception:
                pass
    if hasattr(bar, "name"):
        try:
            return pd.Timestamp(bar.name).normalize()
        except Exception:
            pass
    return None


def _calc_pct_change(bar: pd.Series) -> Optional[float]:
    """Calculate price change percentage from bar data."""
    if "pct_chg" in bar.index:
        val = bar["pct_chg"]
        if pd.notna(val):
            pct = float(val)
            return pct / 100.0 if abs(pct) > 1.0 else pct

    close = bar.get("close")
    pre_close = bar.get("pre_close")
    if close is not None and pre_close is not None and pre_close > 0:
        return (float(close) - float(pre_close)) / float(pre_close)

    return None


def _parse_expiry(symbol: str) -> Optional[pd.Timestamp]:
    """Parse expiry date from futures symbol.

    Symbol format: NIFTY24JUNFUT -> Expiry in June 2024 (last Thursday)

    Args:
        symbol: Futures symbol.

    Returns:
        Expiry timestamp or None if cannot parse.
    """
    upper = symbol.upper()

    # Match pattern: <product><YY><MON>FUT
    m = re.match(r"^([A-Z]+)(\d{2})([A-Z]{3})FUT$", upper)
    if not m:
        return None

    try:
        year = 2000 + int(m.group(2))
        month_str = m.group(3)
        month_map = {
            "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
            "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
        }
        month = month_map.get(month_str)
        if month is None:
            return None

        # Find last Thursday of the month
        expiry = _last_thursday(year, month)
        return pd.Timestamp(expiry)

    except Exception:
        return None


def _last_thursday(year: int, month: int) -> datetime:
    """Find the last Thursday of a given month.

    Args:
        year: Year (e.g., 2024).
        month: Month (1-12).

    Returns:
        datetime of last Thursday.
    """
    import calendar

    # Get last day of month
    last_day = calendar.monthrange(year, month)[1]

    # Find last Thursday (weekday 3)
    for day in range(last_day, last_day - 7, -1):
        if datetime(year, month, day).weekday() == 3:  # Thursday
            return datetime(year, month, day)

    # Fallback (shouldn't happen)
    return datetime(year, month, last_day)
