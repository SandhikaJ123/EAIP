"""India Options (NSE F&O) backtest engine.

Market rules:
  - European-style index options (NIFTY, BANKNIFTY, FINNIFTY)
  - Weekly expiries: Every Thursday (or previous trading day if holiday)
  - Monthly expiries: Last Thursday of month
  - Trading hours: 09:15-15:30 IST (Mon-Fri)
  - Premium-based trading (buy/sell option contracts)

Products:
  - NIFTY Options: Lot size 50, strikes at 50-point intervals
  - BANKNIFTY Options: Lot size 25, strikes at 100-point intervals
  - FINNIFTY Options: Lot size 40, strikes at 50-point intervals

Commission structure:
  - Brokerage: Typically flat ₹20 per order (discount brokers)
  - STT: 0.0625% on premium (sell side) for options
  - Exchange transaction charges: 0.0495% (options)
  - SEBI turnover fee: 0.0001%
  - GST: 18% on brokerage
  - Stamp duty: 0.003% on premium (buy side)
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Dict, Optional, Tuple

import pandas as pd

from backtest.engines.base import BaseEngine


# NSE Options product specifications
_NSE_OPTIONS_SPECS = {
    "NIFTY": {
        "lot_size": 50,
        "strike_interval": 50,
        "margin_pct": 0.15,
    },
    "BANKNIFTY": {
        "lot_size": 25,
        "strike_interval": 100,
        "margin_pct": 0.18,
    },
    "FINNIFTY": {
        "lot_size": 40,
        "strike_interval": 50,
        "margin_pct": 0.16,
    },
}

# Default stock options specification
_DEFAULT_STOCK_OPT_SPEC = {
    "lot_size": 1,
    "strike_interval": 10,
    "margin_pct": 0.20,
}


class IndiaOptionsEngine(BaseEngine):
    """India NSE Options market engine.

    Config keys:
      - brokerage_per_order: default 20.0 (₹20 per order, discount broker)
      - stt_rate: default 0.000625 (0.0625% on premium, sell side)
      - exchange_txn: default 0.000495 (0.0495% for options)
      - sebi_fee: default 0.000001 (0.0001%)
      - gst_rate: default 0.18 (18% GST on brokerage)
      - stamp_duty: default 0.00003 (0.003% on premium, buy side)
      - slippage: default 0.005 (higher for options due to wider spreads)
      - risk_free_rate: default 0.065 (6.5% for Indian treasury)
    """

    def __init__(self, config: dict):
        # Options trading typically doesn't use margin leverage in the same way
        config = {**config, "leverage": config.get("leverage", 1.0)}
        super().__init__(config)

        # Brokerage
        self.brokerage_per_order: float = config.get("brokerage_per_order", 20.0)

        # Statutory charges
        self.stt_rate: float = config.get("stt_rate", 0.000625)
        self.exchange_txn: float = config.get("exchange_txn", 0.000495)
        self.sebi_fee: float = config.get("sebi_fee", 0.000001)
        self.gst_rate: float = config.get("gst_rate", 0.18)
        self.stamp_duty: float = config.get("stamp_duty", 0.00003)

        # Slippage (higher for options)
        self.slippage_rate: float = config.get("slippage", 0.005)

        # Risk-free rate for Greeks calculation
        self.risk_free_rate: float = config.get("risk_free_rate", 0.065)

        # Cache for product specs
        self._product_cache: Dict[str, dict] = {}

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """India options execution rules.

        Args:
            symbol: Options code (e.g., NIFTY24JUN22000CE).
            direction: 1 (buy), -1 (sell/write), 0 (close).
            bar: Current bar data.

        Returns:
            True if the trade is allowed.
        """
        # 1. Check if contract has expired
        if self._is_expired(symbol, bar):
            return False

        # 2. Check if option is deep OTM and illiquid
        # For simplicity, we allow all trades but real implementation should check liquidity
        
        # 3. Premium must be positive
        close = bar.get("close", 0)
        if close <= 0 and direction == 1:  # Can't buy worthless option
            return False

        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """Round to whole lots."""
        return max(int(raw_size), 0)

    def calc_commission(self, size: float, price: float, direction: int, is_open: bool) -> float:
        """India options fee structure.

        Args:
            size: Number of lots.
            price: Option premium per unit.
            direction: 1 (buy), -1 (sell/write), 0 (close).
            is_open: True if opening a position.

        Returns:
            Total transaction cost in INR.
        """
        # Get lot size for premium calculation
        avg_lot_size = 50  # NIFTY lot size as proxy
        premium_value = size * price * avg_lot_size

        total = 0.0

        # 1. Brokerage (flat per order)
        total += self.brokerage_per_order

        # 2. GST on brokerage
        total += self.brokerage_per_order * self.gst_rate

        # 3. Exchange transaction charges
        total += premium_value * self.exchange_txn

        # 4. SEBI turnover fee
        total += premium_value * self.sebi_fee

        # 5. STT (sell-side only for options)
        if not is_open:
            total += premium_value * self.stt_rate

        # 6. Stamp duty (buy-side only)
        if is_open:
            total += premium_value * self.stamp_duty

        return total

    def apply_slippage(self, price: float, direction: int) -> float:
        """Apply slippage based on direction."""
        return price * (1 + direction * self.slippage_rate)

    def calc_greeks(
        self,
        symbol: str,
        spot: float,
        premium: float,
        days_to_expiry: int,
        volatility: float = 0.20,
    ) -> Dict[str, float]:
        """Calculate option Greeks using Black-Scholes model.

        Args:
            symbol: Option symbol (e.g., NIFTY24JUN22000CE).
            spot: Current spot price of underlying.
            premium: Current option premium.
            days_to_expiry: Days until expiry.
            volatility: Implied volatility (decimal, e.g., 0.20 for 20%).

        Returns:
            Dict with delta, gamma, theta, vega, rho.
        """
        parsed = _parse_option_symbol(symbol)
        if not parsed.get("is_option"):
            return {"delta": 0, "gamma": 0, "theta": 0, "vega": 0, "rho": 0}

        strike = parsed.get("strike", spot)
        is_call = parsed.get("option_type") == "CE"

        T = max(days_to_expiry / 365.0, 0.001)  # Time to expiry in years
        r = self.risk_free_rate
        sigma = volatility

        return _black_scholes_greeks(spot, strike, T, r, sigma, is_call)

    def _get_product_spec(self, symbol: str) -> dict:
        """Get product specification for the symbol."""
        if symbol in self._product_cache:
            return self._product_cache[symbol]

        parsed = _parse_option_symbol(symbol)
        underlying = parsed.get("underlying", "")

        for idx, spec in _NSE_OPTIONS_SPECS.items():
            if underlying.upper().startswith(idx):
                self._product_cache[symbol] = spec
                return spec

        self._product_cache[symbol] = _DEFAULT_STOCK_OPT_SPEC
        return _DEFAULT_STOCK_OPT_SPEC

    def _is_expired(self, symbol: str, bar: pd.Series) -> bool:
        """Check if the option contract has expired."""
        expiry = _parse_expiry(symbol)
        if expiry is None:
            return False

        bar_date = _bar_date(bar)
        if bar_date is None:
            return False

        return bar_date > expiry


# ── Greeks Calculation (Black-Scholes) ──


def _black_scholes_greeks(
    S: float, K: float, T: float, r: float, sigma: float, is_call: bool
) -> Dict[str, float]:
    """Calculate Black-Scholes Greeks.

    Args:
        S: Spot price.
        K: Strike price.
        T: Time to expiry (years).
        r: Risk-free rate.
        sigma: Volatility.
        is_call: True for call, False for put.

    Returns:
        Dict with delta, gamma, theta, vega, rho.
    """
    try:
        from scipy.stats import norm
    except ImportError:
        # Fallback if scipy not available
        return {"delta": 0.5 if is_call else -0.5, "gamma": 0, "theta": 0, "vega": 0, "rho": 0}

    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        return {"delta": 0, "gamma": 0, "theta": 0, "vega": 0, "rho": 0}

    sqrt_T = math.sqrt(T)
    d1 = (math.log(S / K) + (r + sigma**2 / 2) * T) / (sigma * sqrt_T)
    d2 = d1 - sigma * sqrt_T

    # Standard normal PDF and CDF
    n_d1 = norm.pdf(d1)
    N_d1 = norm.cdf(d1)
    N_d2 = norm.cdf(d2)

    if is_call:
        delta = N_d1
        theta = (-S * n_d1 * sigma / (2 * sqrt_T)
                 - r * K * math.exp(-r * T) * N_d2) / 365
        rho = K * T * math.exp(-r * T) * N_d2 / 100
    else:
        delta = N_d1 - 1
        theta = (-S * n_d1 * sigma / (2 * sqrt_T)
                 + r * K * math.exp(-r * T) * norm.cdf(-d2)) / 365
        rho = -K * T * math.exp(-r * T) * norm.cdf(-d2) / 100

    gamma = n_d1 / (S * sigma * sqrt_T)
    vega = S * n_d1 * sqrt_T / 100

    return {
        "delta": round(delta, 4),
        "gamma": round(gamma, 6),
        "theta": round(theta, 4),
        "vega": round(vega, 4),
        "rho": round(rho, 4),
    }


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


def _parse_option_symbol(symbol: str) -> dict:
    """Parse option symbol into components.

    Symbol format: NIFTY24JUN22000CE

    Args:
        symbol: Option symbol.

    Returns:
        Dict with underlying, expiry_year, expiry_month, strike, option_type, is_option.
    """
    upper = symbol.upper()
    result = {"raw": upper, "is_option": False}

    # Match pattern: <product><YY><MON><strike><CE|PE>
    m = re.match(r"^([A-Z]+)(\d{2})([A-Z]{3})(\d+)(CE|PE)$", upper)
    if not m:
        return result

    result.update({
        "underlying": m.group(1),
        "expiry_year": 2000 + int(m.group(2)),
        "expiry_month": m.group(3),
        "strike": float(m.group(4)),
        "option_type": m.group(5),
        "is_option": True,
    })
    return result


def _parse_expiry(symbol: str) -> Optional[pd.Timestamp]:
    """Parse expiry date from option symbol.

    For monthly options: Last Thursday of the month
    For weekly options: Every Thursday

    Args:
        symbol: Option symbol.

    Returns:
        Expiry timestamp or None.
    """
    parsed = _parse_option_symbol(symbol)
    if not parsed.get("is_option"):
        return None

    try:
        year = parsed["expiry_year"]
        month_str = parsed["expiry_month"]
        month_map = {
            "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
            "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
        }
        month = month_map.get(month_str)
        if month is None:
            return None

        # Monthly expiry: last Thursday
        expiry = _last_thursday(year, month)
        return pd.Timestamp(expiry)

    except Exception:
        return None


def _last_thursday(year: int, month: int) -> datetime:
    """Find the last Thursday of a given month."""
    import calendar

    last_day = calendar.monthrange(year, month)[1]

    for day in range(last_day, last_day - 7, -1):
        if datetime(year, month, day).weekday() == 3:  # Thursday
            return datetime(year, month, day)

    return datetime(year, month, last_day)


def _days_to_expiry(symbol: str, current_date: pd.Timestamp) -> int:
    """Calculate days to expiry.

    Args:
        symbol: Option symbol.
        current_date: Current date.

    Returns:
        Days to expiry (0 if expired).
    """
    expiry = _parse_expiry(symbol)
    if expiry is None:
        return 0

    delta = (expiry - current_date).days
    return max(delta, 0)
