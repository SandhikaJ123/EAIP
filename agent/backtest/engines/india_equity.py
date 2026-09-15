"""India equity (NSE/BSE) backtest engine.

Market rules (as of 2024):
  - T+1 settlement: Can sell day after purchase (changed from T+2 in Jan 2023)
  - Short selling: Allowed via Securities Lending and Borrowing (SLBM)
  - Price limits: Dynamic circuit breakers (±5%, ±10%, ±20% based on index movement)
  - Minimum lot: 1 share (no 100-share minimum like China)
  - Trading hours: 09:15-15:30 IST (Mon-Fri)

Commission structure:
  - Brokerage: 0.01% - 0.05% (discount brokers) or 0.1% - 0.5% (full-service)
  - STT (Securities Transaction Tax): 0.1% on sell (delivery), 0.025% on sell (intraday)
  - Exchange transaction charges: 0.00345% (NSE), 0.00375% (BSE)
  - SEBI turnover fee: 0.0001%
  - GST: 18% on brokerage
  - Stamp duty: 0.015% on buy side
"""

from __future__ import annotations

from typing import Dict, Optional

import pandas as pd

from backtest.engines.base import BaseEngine


class IndiaEquityEngine(BaseEngine):
    """India equity market engine (NSE/BSE).

    Config keys:
      - brokerage_rate: default 0.0003 (0.03%, discount broker)
      - brokerage_min: default 0.0 (no minimum for discount brokers)
      - stt_delivery: default 0.001 (0.1% on sell for delivery trades)
      - stt_intraday: default 0.00025 (0.025% on sell for intraday)
      - exchange_txn: default 0.0000345 (NSE transaction charges)
      - sebi_fee: default 0.000001 (SEBI turnover fee)
      - gst_rate: default 0.18 (18% GST on brokerage)
      - stamp_duty: default 0.00015 (0.015% on buy)
      - slippage: default 0.001
      - is_intraday: default False (delivery trading by default)
    """

    def __init__(self, config: dict):
        # India equity: no leverage by default (margin trading requires separate approval)
        config = {**config, "leverage": config.get("leverage", 1.0)}
        super().__init__(config)

        # Brokerage
        self.brokerage_rate: float = config.get("brokerage_rate", 0.0003)
        self.brokerage_min: float = config.get("brokerage_min", 0.0)

        # STT (Securities Transaction Tax)
        self.stt_delivery: float = config.get("stt_delivery", 0.001)
        self.stt_intraday: float = config.get("stt_intraday", 0.00025)

        # Other charges
        self.exchange_txn: float = config.get("exchange_txn", 0.0000345)
        self.sebi_fee: float = config.get("sebi_fee", 0.000001)
        self.gst_rate: float = config.get("gst_rate", 0.18)
        self.stamp_duty: float = config.get("stamp_duty", 0.00015)

        # Slippage
        self.slippage_rate: float = config.get("slippage", 0.001)

        # Trading mode
        self.is_intraday: bool = config.get("is_intraday", False)

        # Track entry dates for T+1 enforcement
        self._entry_dates: Dict[str, Optional[pd.Timestamp]] = {}

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """India equity execution rules.

        Args:
            symbol: Stock code (e.g. RELIANCE.NS, 500325.BO).
            direction: 1 (buy), -1 (short), 0 (sell/close).
            bar: Current bar (needs 'close', 'pre_close' or 'pct_chg').

        Returns:
            True if the trade is allowed.
        """
        # 1. T+1 enforcement: can't sell shares bought today (delivery mode)
        if direction == 0 and not self.is_intraday:
            pos = self.positions.get(symbol)
            if pos is not None:
                bar_date = _bar_date(bar)
                entry_date = _pos_entry_date(pos)
                if bar_date is not None and entry_date is not None:
                    if bar_date <= entry_date:
                        return False

        # 2. Circuit breaker check
        pct_chg = _calc_pct_change(bar)
        if pct_chg is not None:
            # Dynamic circuit breakers based on index movement
            # Simplified: use 10% as default individual stock limit
            limit = _circuit_limit(symbol, bar)
            if direction == 1 and pct_chg >= limit - 0.001:
                return False  # Upper circuit: can't buy
            if direction in (0, -1) and pct_chg <= -limit + 0.001:
                return False  # Lower circuit: can't sell

        # 3. Short selling allowed (via SLBM) but may have restrictions
        # For simplicity, allow shorts but real implementation should check SLBM availability
        # if direction == -1:
        #     return False  # Uncomment to disable shorting

        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """Round to whole shares (no lot restriction in India)."""
        return max(int(raw_size), 0)

    def calc_commission(self, size: float, price: float, direction: int, is_open: bool) -> float:
        """India equity fee structure.

        Total cost includes:
        - Brokerage (both buy and sell)
        - STT (on sell only - delivery or intraday rate)
        - Exchange transaction charges (bilateral)
        - SEBI turnover fee (bilateral)
        - GST (on brokerage)
        - Stamp duty (on buy only)

        Args:
            size: Number of shares.
            price: Execution price per share.
            direction: 1 (buy/long), -1 (short), 0 (sell/close).
            is_open: True if opening a position.

        Returns:
            Total transaction cost in INR.
        """
        notional = size * price
        total = 0.0

        # 1. Brokerage (bilateral)
        brokerage = max(notional * self.brokerage_rate, self.brokerage_min)
        total += brokerage

        # 2. GST on brokerage
        total += brokerage * self.gst_rate

        # 3. Exchange transaction charges (bilateral)
        total += notional * self.exchange_txn

        # 4. SEBI turnover fee (bilateral)
        total += notional * self.sebi_fee

        # 5. STT (sell-side only)
        if not is_open:
            stt_rate = self.stt_intraday if self.is_intraday else self.stt_delivery
            total += notional * stt_rate

        # 6. Stamp duty (buy-side only)
        if is_open:
            total += notional * self.stamp_duty

        return total

    def apply_slippage(self, price: float, direction: int) -> float:
        """Apply slippage based on direction.

        Args:
            price: Quoted price.
            direction: 1 for buy, -1 for sell.

        Returns:
            Executed price after slippage.
        """
        return price * (1 + direction * self.slippage_rate)


# ── Helpers ──


def _bar_date(bar: pd.Series) -> Optional[pd.Timestamp]:
    """Extract date from bar, handling various column names."""
    for col in ("trade_date", "date", "Date"):
        if col in bar.index:
            val = bar[col]
            try:
                return pd.Timestamp(val).normalize()
            except Exception:
                pass
    # Fall back to bar name (index timestamp)
    if hasattr(bar, "name"):
        try:
            return pd.Timestamp(bar.name).normalize()
        except Exception:
            pass
    return None


def _pos_entry_date(pos) -> Optional[pd.Timestamp]:
    """Extract entry date from position."""
    if pos is None:
        return None
    entry_time = getattr(pos, "entry_time", None)
    if entry_time is not None:
        try:
            return pd.Timestamp(entry_time).normalize()
        except Exception:
            pass
    return None


def _calc_pct_change(bar: pd.Series) -> Optional[float]:
    """Calculate price change percentage from bar data."""
    # Check for explicit pct_chg column
    if "pct_chg" in bar.index:
        val = bar["pct_chg"]
        if pd.notna(val):
            # Some sources report as percentage (5.0 = 5%), others as decimal (0.05 = 5%)
            pct = float(val)
            return pct / 100.0 if abs(pct) > 1.0 else pct

    # Calculate from close and pre_close
    close = bar.get("close")
    pre_close = bar.get("pre_close")
    if close is not None and pre_close is not None and pre_close > 0:
        return (float(close) - float(pre_close)) / float(pre_close)

    return None


def _circuit_limit(symbol: str, bar: pd.Series) -> float:
    """Determine circuit limit for the symbol.

    India uses dynamic circuit breakers based on:
    - Previous day's close
    - Index movement
    - Liquidity category

    For simplicity, use 10% as default (most large-cap stocks).
    Small-cap stocks may have 5% or 20% limits.

    Args:
        symbol: Stock code.
        bar: Current bar data.

    Returns:
        Circuit limit as fraction (0.05, 0.10, or 0.20).
    """
    # TODO: Implement proper circuit limit lookup based on exchange data
    # For now, return 10% as default for delivery trading
    # Small-cap stocks (below certain MCAP threshold) typically have stricter limits

    upper = symbol.upper()

    # Index derivatives have no separate circuit breakers
    if any(idx in upper for idx in ["NIFTY", "BANKNIFTY", "FINNIFTY"]):
        return 0.20

    # Default: 10% for most stocks
    return 0.10


def _is_nse(symbol: str) -> bool:
    """Check if symbol is from NSE."""
    return symbol.upper().endswith(".NS")


def _is_bse(symbol: str) -> bool:
    """Check if symbol is from BSE."""
    return symbol.upper().endswith(".BO")
