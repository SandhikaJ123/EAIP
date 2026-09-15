"""MCX Commodity backtest engine.

Market rules:
  - T+0 trading: Can open and close positions same day
  - Extended trading hours: 09:00-23:30 IST (varies by commodity)
  - Settlement: Daily mark-to-market
  - Delivery: Cash settlement for most retail traders

Products:
  - GOLD: Lot size 1 kg, tick ₹1
  - GOLDM: Lot size 100g, tick ₹1
  - GOLDPETAL: Lot size 1g, tick ₹1
  - SILVER: Lot size 30 kg, tick ₹1
  - SILVERM: Lot size 5 kg, tick ₹1
  - SILVERMIC: Lot size 1 kg, tick ₹1
  - CRUDEOIL: Lot size 100 bbl, tick ₹1
  - NATURALGAS: Lot size 1250 mmBtu, tick ₹0.10
  - COPPER: Lot size 2500 kg, tick ₹0.05
  - And more...

Commission structure:
  - Brokerage: Typically flat ₹20-40 per order (discount brokers)
  - CTT (Commodity Transaction Tax): 0.01% on non-agri sell side
  - Exchange transaction charges: Varies by commodity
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


# MCX product specifications
_MCX_PRODUCTS = {
    "GOLD": {
        "lot_size": 100,       # 100 grams (1 kg = 10 lots for Big Gold)
        "tick_size": 1.0,
        "margin_pct": 0.05,    # 5% initial margin
        "multiplier": 100.0,   # ₹ per gram * 100g
        "unit": "grams",
    },
    "GOLDM": {
        "lot_size": 10,        # 10 grams (Mini Gold)
        "tick_size": 1.0,
        "margin_pct": 0.05,
        "multiplier": 10.0,
        "unit": "grams",
    },
    "GOLDPETAL": {
        "lot_size": 1,         # 1 gram
        "tick_size": 1.0,
        "margin_pct": 0.05,
        "multiplier": 1.0,
        "unit": "grams",
    },
    "SILVER": {
        "lot_size": 30,        # 30 kg
        "tick_size": 1.0,
        "margin_pct": 0.06,
        "multiplier": 30.0,    # ₹ per kg * 30 kg
        "unit": "kg",
    },
    "SILVERM": {
        "lot_size": 5,         # 5 kg (Mini Silver)
        "tick_size": 1.0,
        "margin_pct": 0.06,
        "multiplier": 5.0,
        "unit": "kg",
    },
    "SILVERMIC": {
        "lot_size": 1,         # 1 kg (Micro Silver)
        "tick_size": 1.0,
        "margin_pct": 0.06,
        "multiplier": 1.0,
        "unit": "kg",
    },
    "CRUDEOIL": {
        "lot_size": 100,       # 100 barrels
        "tick_size": 1.0,
        "margin_pct": 0.07,
        "multiplier": 100.0,
        "unit": "barrels",
    },
    "NATURALGAS": {
        "lot_size": 1250,      # 1250 mmBtu
        "tick_size": 0.10,
        "margin_pct": 0.10,
        "multiplier": 1250.0,
        "unit": "mmBtu",
    },
    "COPPER": {
        "lot_size": 2500,      # 2500 kg (2.5 MT)
        "tick_size": 0.05,
        "margin_pct": 0.06,
        "multiplier": 2500.0,
        "unit": "kg",
    },
    "ZINC": {
        "lot_size": 5000,      # 5000 kg (5 MT)
        "tick_size": 0.05,
        "margin_pct": 0.06,
        "multiplier": 5000.0,
        "unit": "kg",
    },
    "LEAD": {
        "lot_size": 5000,      # 5000 kg (5 MT)
        "tick_size": 0.05,
        "margin_pct": 0.06,
        "multiplier": 5000.0,
        "unit": "kg",
    },
    "ALUMINIUM": {
        "lot_size": 5000,      # 5000 kg (5 MT)
        "tick_size": 0.05,
        "margin_pct": 0.06,
        "multiplier": 5000.0,
        "unit": "kg",
    },
    "NICKEL": {
        "lot_size": 1500,      # 1500 kg (1.5 MT)
        "tick_size": 0.10,
        "margin_pct": 0.08,
        "multiplier": 1500.0,
        "unit": "kg",
    },
    "COTTON": {
        "lot_size": 25,        # 25 bales
        "tick_size": 10.0,
        "margin_pct": 0.05,
        "multiplier": 25.0,
        "unit": "bales",
    },
}

# Default specification for unknown products
_DEFAULT_PRODUCT_SPEC = {
    "lot_size": 1,
    "tick_size": 1.0,
    "margin_pct": 0.10,
    "multiplier": 1.0,
    "unit": "units",
}


class MCXCommodityEngine(FuturesBaseEngine):
    """MCX Commodity market engine.

    Config keys:
      - brokerage_per_order: default 20.0 (₹20 per order, discount broker)
      - ctt_rate: default 0.0001 (0.01% CTT on sell side)
      - exchange_txn: default 0.000026 (0.0026%)
      - sebi_fee: default 0.000001 (0.0001%)
      - gst_rate: default 0.18 (18% GST on brokerage)
      - stamp_duty: default 0.00002 (0.002% on buy)
      - slippage: default 0.001
      - leverage: default 15.0 (high leverage available in commodities)
    """

    def __init__(self, config: dict):
        # Set default leverage for commodities
        config = {**config, "leverage": config.get("leverage", 15.0)}
        super().__init__(config)

        # Brokerage
        self.brokerage_per_order: float = config.get("brokerage_per_order", 20.0)

        # Statutory charges
        self.ctt_rate: float = config.get("ctt_rate", 0.0001)
        self.exchange_txn: float = config.get("exchange_txn", 0.000026)
        self.sebi_fee: float = config.get("sebi_fee", 0.000001)
        self.gst_rate: float = config.get("gst_rate", 0.18)
        self.stamp_duty: float = config.get("stamp_duty", 0.00002)

        # Slippage
        self.slippage_rate: float = config.get("slippage", 0.001)

        # Cache for product specs
        self._product_cache: Dict[str, dict] = {}

    def get_contract_multiplier(self, symbol: str) -> float:
        """Get contract multiplier for the commodity.

        Args:
            symbol: Commodity symbol (e.g., GOLDM24JUN).

        Returns:
            Contract multiplier (lot size * unit value).
        """
        spec = self._get_product_spec(symbol)
        return spec["multiplier"]

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """MCX commodity execution rules.

        Args:
            symbol: Commodity code (e.g., GOLDM24JUN).
            direction: 1 (long), -1 (short), 0 (close).
            bar: Current bar data.

        Returns:
            True if the trade is allowed.
        """
        # 1. Check if contract has expired
        if self._is_expired(symbol, bar):
            return False

        # 2. Check price limits (MCX has dynamic price bands)
        pct_chg = _calc_pct_change(bar)
        if pct_chg is not None:
            # MCX typically has 3-6% daily price limits depending on commodity
            limit = self._get_price_limit(symbol)
            if abs(pct_chg) >= limit - 0.001:
                return False

        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """Round to whole lots."""
        return max(int(raw_size), 0)

    def calc_commission(self, size: float, price: float, direction: int, is_open: bool) -> float:
        """MCX commodity fee structure.

        Args:
            size: Number of lots.
            price: Price per unit.
            direction: 1 (buy), -1 (sell), 0 (close).
            is_open: True if opening a position.

        Returns:
            Total transaction cost in INR.
        """
        # Get multiplier for notional calculation
        avg_multiplier = 100  # Using GOLD multiplier as proxy
        notional = size * price * avg_multiplier

        total = 0.0

        # 1. Brokerage (flat per order)
        total += self.brokerage_per_order

        # 2. GST on brokerage
        total += self.brokerage_per_order * self.gst_rate

        # 3. Exchange transaction charges
        total += notional * self.exchange_txn

        # 4. SEBI turnover fee
        total += notional * self.sebi_fee

        # 5. CTT (sell-side only for non-agricultural commodities)
        if not is_open:
            total += notional * self.ctt_rate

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
            symbol: Commodity symbol (e.g., GOLDM24JUN, CRUDEOIL24JUL).

        Returns:
            Product specification dict.
        """
        if symbol in self._product_cache:
            return self._product_cache[symbol]

        upper = symbol.upper()

        # Find matching product
        for product, spec in _MCX_PRODUCTS.items():
            if upper.startswith(product):
                self._product_cache[symbol] = spec
                return spec

        self._product_cache[symbol] = _DEFAULT_PRODUCT_SPEC
        return _DEFAULT_PRODUCT_SPEC

    def _get_price_limit(self, symbol: str) -> float:
        """Get daily price limit for the commodity.

        Args:
            symbol: Commodity symbol.

        Returns:
            Price limit as fraction (e.g., 0.04 for 4%).
        """
        upper = symbol.upper()

        # Different commodities have different limits
        if upper.startswith(("GOLD", "SILVER")):
            return 0.03  # 3% for precious metals
        elif upper.startswith("CRUDEOIL"):
            return 0.04  # 4% for crude oil
        elif upper.startswith("NATURALGAS"):
            return 0.06  # 6% for natural gas (more volatile)
        else:
            return 0.04  # 4% default for base metals

    def _is_expired(self, symbol: str, bar: pd.Series) -> bool:
        """Check if the commodity contract has expired.

        Args:
            symbol: Commodity symbol (e.g., GOLDM24JUN).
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
    """Parse expiry date from commodity symbol.

    Symbol format: GOLDM24JUN -> Expiry in June 2024

    Args:
        symbol: Commodity symbol.

    Returns:
        Expiry timestamp or None.
    """
    upper = symbol.upper()

    # Match pattern: <product><YY><MON> or <product><YY><MON><DD>
    m = re.match(r"^([A-Z]+)(\d{2})([A-Z]{3})(\d{2})?$", upper)
    if not m:
        return None

    try:
        year = 2000 + int(m.group(2))
        month_str = m.group(3)
        day_str = m.group(4)

        month_map = {
            "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
            "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
        }
        month = month_map.get(month_str)
        if month is None:
            return None

        if day_str:
            # Specific day expiry
            day = int(day_str)
            return pd.Timestamp(datetime(year, month, day))
        else:
            # Last trading day of month (typically 5th of next month for MCX)
            # Simplified: use 5th of the expiry month
            return pd.Timestamp(datetime(year, month, 5))

    except Exception:
        return None
