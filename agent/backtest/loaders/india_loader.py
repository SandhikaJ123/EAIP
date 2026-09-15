"""India market data loader: NSE/BSE equity, NSE F&O, MCX commodities.

Supports multiple data sources with automatic fallback:
  1. nsepy / jugaad-data for NSE historical data (free, no auth)
  2. yfinance for .NS/.BO symbols (free, no auth, broader coverage)

Symbol formats:
  - NSE equity: RELIANCE.NS, INFY.NS, SBIN.NS
  - BSE equity: 500325.BO, INFY.BO, RELIANCE.BO
  - NSE Futures: NIFTY24JUNFUT, BANKNIFTY24AUGFUT
  - NSE Options: NIFTY24JUN22000CE, BANKNIFTY24AUG48000PE
  - MCX: GOLDM24JUN, CRUDEOIL24JUL (limited support via jugaad-data)
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Dict, List, Optional

import pandas as pd

from backtest.loaders.base import validate_date_range
from backtest.loaders.registry import register

logger = logging.getLogger(__name__)

_OHLCV_COLUMNS = ["open", "high", "low", "close", "volume"]


def _is_nse_equity(code: str) -> bool:
    """Check if symbol is NSE equity (.NS suffix)."""
    return code.upper().endswith(".NS")


def _is_bse_equity(code: str) -> bool:
    """Check if symbol is BSE equity (.BO suffix)."""
    return code.upper().endswith(".BO")


def _is_india_equity(code: str) -> bool:
    """Check if symbol is Indian equity (NSE or BSE)."""
    return _is_nse_equity(code) or _is_bse_equity(code)


def _is_nse_fno(code: str) -> bool:
    """Check if symbol is NSE F&O (futures or options)."""
    upper = code.upper()
    # Index futures: NIFTY24JUNFUT, BANKNIFTY24AUGFUT
    if re.match(r"^(NIFTY|BANKNIFTY|FINNIFTY)\d{2}[A-Z]{3}FUT$", upper):
        return True
    # Index options: NIFTY24JUN22000CE
    if re.match(r"^(NIFTY|BANKNIFTY|FINNIFTY)\d{2}[A-Z]{3}\d+(CE|PE)$", upper):
        return True
    # Stock futures: RELIANCE24JUNFUT
    if re.match(r"^[A-Z]+\d{2}[A-Z]{3}FUT$", upper):
        return True
    # Stock options: RELIANCE24JUN2500CE
    if re.match(r"^[A-Z]+\d{2}[A-Z]{3}\d+(CE|PE)$", upper):
        return True
    return False


def _is_mcx(code: str) -> bool:
    """Check if symbol is MCX commodity."""
    upper = code.upper()
    mcx_products = [
        "GOLD", "GOLDM", "GOLDPETAL", "SILVER", "SILVERM", "SILVERMIC",
        "CRUDEOIL", "NATURALGAS", "COPPER", "ZINC", "LEAD", "ALUMINIUM",
        "NICKEL", "COTTON",
    ]
    for product in mcx_products:
        if upper.startswith(product):
            return True
    return False


def _strip_suffix(code: str) -> str:
    """Remove exchange suffix from symbol."""
    upper = code.upper()
    if upper.endswith(".NS") or upper.endswith(".BO"):
        return upper[:-3]
    return upper


def _parse_fno_symbol(code: str) -> dict:
    """Parse F&O symbol into components.

    Args:
        code: Symbol like NIFTY24JUNFUT or NIFTY24JUN22000CE

    Returns:
        Dict with underlying, expiry_year, expiry_month, strike (if option),
        option_type (CE/PE if option), is_future flag.
    """
    upper = code.upper()
    result = {"raw": upper, "is_future": False, "is_option": False}

    # Index futures: NIFTY24JUNFUT
    m = re.match(r"^([A-Z]+)(\d{2})([A-Z]{3})FUT$", upper)
    if m:
        result.update({
            "underlying": m.group(1),
            "expiry_year": int("20" + m.group(2)),
            "expiry_month": m.group(3),
            "is_future": True,
        })
        return result

    # Options: NIFTY24JUN22000CE
    m = re.match(r"^([A-Z]+)(\d{2})([A-Z]{3})(\d+)(CE|PE)$", upper)
    if m:
        result.update({
            "underlying": m.group(1),
            "expiry_year": int("20" + m.group(2)),
            "expiry_month": m.group(3),
            "strike": float(m.group(4)),
            "option_type": m.group(5),
            "is_option": True,
        })
        return result

    return result


def _month_to_num(month_str: str) -> int:
    """Convert month abbreviation to number."""
    months = {
        "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
        "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
    }
    return months.get(month_str.upper(), 1)


def _fetch_nse_equity_nsepy(symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch NSE equity data using nsepy library.

    Args:
        symbol: NSE symbol without suffix (e.g., RELIANCE).
        start_date: Start date (YYYY-MM-DD).
        end_date: End date (YYYY-MM-DD).

    Returns:
        OHLCV DataFrame or empty DataFrame on failure.
    """
    try:
        from nsepy import get_history
    except ImportError:
        logger.debug("nsepy not installed, skipping nsepy fetch")
        return pd.DataFrame()

    try:
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
        df = get_history(symbol=symbol, start=start, end=end)

        if df.empty:
            return pd.DataFrame()

        # Normalize column names
        df = df.reset_index()
        col_map = {
            "Date": "trade_date",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
            "Turnover": "turnover",
        }
        df = df.rename(columns=col_map)

        # Ensure required columns exist
        for col in _OHLCV_COLUMNS:
            if col not in df.columns:
                if col == "volume":
                    df[col] = 0.0
                else:
                    return pd.DataFrame()

        df = df[["trade_date"] + _OHLCV_COLUMNS].copy()
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        df = df.set_index("trade_date").sort_index()
        return df

    except Exception as e:
        logger.debug("nsepy fetch failed for %s: %s", symbol, e)
        return pd.DataFrame()


def _fetch_nse_equity_jugaad(symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch NSE equity data using jugaad-data library.

    Args:
        symbol: NSE symbol without suffix (e.g., RELIANCE).
        start_date: Start date (YYYY-MM-DD).
        end_date: End date (YYYY-MM-DD).

    Returns:
        OHLCV DataFrame or empty DataFrame on failure.
    """
    try:
        from jugaad_data.nse import stock_df
    except ImportError:
        logger.debug("jugaad-data not installed, skipping jugaad fetch")
        return pd.DataFrame()

    try:
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
        df = stock_df(symbol=symbol, from_date=start, to_date=end)

        if df.empty:
            return pd.DataFrame()

        # Normalize column names (jugaad-data uses different names)
        col_map = {
            "DATE": "trade_date",
            "OPEN": "open",
            "HIGH": "high",
            "LOW": "low",
            "CLOSE": "close",
            "VOLUME": "volume",
            "CH_TRADE_HIGH_PRICE": "high",
            "CH_TRADE_LOW_PRICE": "low",
            "CH_OPENING_PRICE": "open",
            "CH_CLOSING_PRICE": "close",
            "CH_TOT_TRADED_QTY": "volume",
        }
        df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

        # Ensure required columns exist
        for col in _OHLCV_COLUMNS:
            if col not in df.columns:
                if col == "volume":
                    df[col] = 0.0
                else:
                    return pd.DataFrame()

        if "trade_date" in df.columns:
            df["trade_date"] = pd.to_datetime(df["trade_date"])
            df = df.set_index("trade_date")

        df = df[_OHLCV_COLUMNS].copy()
        df = df.sort_index()
        return df

    except Exception as e:
        logger.debug("jugaad fetch failed for %s: %s", symbol, e)
        return pd.DataFrame()


def _fetch_yfinance(code: str, start_date: str, end_date: str, interval: str = "1d") -> pd.DataFrame:
    """Fetch data using yfinance (supports .NS and .BO symbols).

    Args:
        code: Full symbol with suffix (e.g., RELIANCE.NS).
        start_date: Start date (YYYY-MM-DD).
        end_date: End date (YYYY-MM-DD).
        interval: Data interval (1d, 1h, etc.).

    Returns:
        OHLCV DataFrame or empty DataFrame on failure.
    """
    try:
        import yfinance as yf
    except ImportError:
        logger.debug("yfinance not installed, skipping yfinance fetch")
        return pd.DataFrame()

    try:
        ticker = yf.Ticker(code)
        df = ticker.history(start=start_date, end=end_date, interval=interval)

        if df.empty:
            return pd.DataFrame()

        # Normalize column names
        col_map = {
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
        df = df.rename(columns=col_map)

        # Ensure required columns exist
        for col in _OHLCV_COLUMNS:
            if col not in df.columns:
                if col == "volume":
                    df[col] = 0.0
                else:
                    return pd.DataFrame()

        df = df[_OHLCV_COLUMNS].copy()
        df.index = pd.to_datetime(df.index)
        if df.index.tz is not None:
            df.index = df.index.tz_localize(None)
        df.index.name = "trade_date"
        df = df.sort_index()
        return df

    except Exception as e:
        logger.debug("yfinance fetch failed for %s: %s", code, e)
        return pd.DataFrame()


def _fetch_nse_derivatives_nsepy(
    symbol: str,
    start_date: str,
    end_date: str,
    *,
    is_future: bool = True,
    strike: float = None,
    option_type: str = None,
    expiry_month: int = None,
    expiry_year: int = None,
) -> pd.DataFrame:
    """Fetch NSE derivatives (F&O) data using nsepy.

    Args:
        symbol: Underlying symbol (e.g., NIFTY, BANKNIFTY, RELIANCE).
        start_date: Start date (YYYY-MM-DD).
        end_date: End date (YYYY-MM-DD).
        is_future: True for futures, False for options.
        strike: Strike price (for options).
        option_type: CE or PE (for options).
        expiry_month: Expiry month (1-12).
        expiry_year: Expiry year (e.g., 2024).

    Returns:
        OHLCV DataFrame or empty DataFrame on failure.
    """
    try:
        from nsepy import get_history
        from nsepy.derivatives import get_expiry_date
    except ImportError:
        logger.debug("nsepy not installed, skipping derivatives fetch")
        return pd.DataFrame()

    try:
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")

        # Get expiry date
        expiry = get_expiry_date(year=expiry_year, month=expiry_month)

        if is_future:
            df = get_history(
                symbol=symbol,
                start=start,
                end=end,
                futures=True,
                expiry_date=expiry,
            )
        else:
            df = get_history(
                symbol=symbol,
                start=start,
                end=end,
                option_type=option_type,
                strike_price=strike,
                expiry_date=expiry,
            )

        if df.empty:
            return pd.DataFrame()

        # Normalize columns
        df = df.reset_index()
        col_map = {
            "Date": "trade_date",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
            "Number of Contracts": "volume",
            "Turnover": "turnover",
            "Open Interest": "oi",
        }
        df = df.rename(columns=col_map)

        for col in _OHLCV_COLUMNS:
            if col not in df.columns:
                if col == "volume":
                    df[col] = 0.0
                else:
                    return pd.DataFrame()

        df = df[["trade_date"] + _OHLCV_COLUMNS].copy()
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        df = df.set_index("trade_date").sort_index()
        return df

    except Exception as e:
        logger.debug("nsepy derivatives fetch failed for %s: %s", symbol, e)
        return pd.DataFrame()


@register
class DataLoader:
    """India market data loader (NSE/BSE equity, NSE F&O, MCX).

    Uses nsepy/jugaad-data with yfinance fallback for equity.
    F&O data primarily from nsepy when available.
    """

    name = "india"
    markets = {"india_equity", "india_futures", "india_options", "mcx_commodity"}
    requires_auth = False

    def is_available(self) -> bool:
        """Available if at least yfinance is installed (minimum requirement)."""
        try:
            import yfinance  # noqa: F401
            return True
        except ImportError:
            return False

    def __init__(self) -> None:
        pass

    def fetch(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        *,
        interval: str = "1D",
        fields: Optional[List[str]] = None,
    ) -> Dict[str, pd.DataFrame]:
        """Fetch OHLCV data for Indian market symbols.

        Args:
            codes: List of symbols (e.g., ["RELIANCE.NS", "NIFTY24JUNFUT"]).
            start_date: Start date (YYYY-MM-DD).
            end_date: End date (YYYY-MM-DD).
            interval: Data interval ("1D" for daily).
            fields: Not used, kept for API compatibility.

        Returns:
            Dict mapping each code to its OHLCV DataFrame.
        """
        validate_date_range(start_date, end_date)
        result: Dict[str, pd.DataFrame] = {}

        # Map interval to yfinance format
        interval_map = {"1D": "1d", "1W": "1wk", "1M": "1mo"}
        yf_interval = interval_map.get(interval.upper(), "1d")

        for code in codes:
            df = pd.DataFrame()

            if _is_india_equity(code):
                # Try NSE equity loaders in order: nsepy → jugaad → yfinance
                symbol = _strip_suffix(code)

                # Try nsepy first
                df = _fetch_nse_equity_nsepy(symbol, start_date, end_date)

                # Fallback to jugaad-data
                if df.empty:
                    df = _fetch_nse_equity_jugaad(symbol, start_date, end_date)

                # Fallback to yfinance
                if df.empty:
                    df = _fetch_yfinance(code, start_date, end_date, yf_interval)

            elif _is_nse_fno(code):
                # Parse F&O symbol and fetch from nsepy
                parsed = _parse_fno_symbol(code)
                if parsed.get("is_future") or parsed.get("is_option"):
                    df = _fetch_nse_derivatives_nsepy(
                        symbol=parsed["underlying"],
                        start_date=start_date,
                        end_date=end_date,
                        is_future=parsed.get("is_future", False),
                        strike=parsed.get("strike"),
                        option_type=parsed.get("option_type"),
                        expiry_month=_month_to_num(parsed.get("expiry_month", "JAN")),
                        expiry_year=parsed.get("expiry_year", datetime.now().year),
                    )

            elif _is_mcx(code):
                # MCX commodities - limited support, try jugaad-data
                logger.warning("MCX commodity data support is limited: %s", code)
                # Future: Add dedicated MCX data source

            if df.empty:
                logger.warning("No data found for %s", code)
                result[code] = pd.DataFrame(columns=_OHLCV_COLUMNS)
            else:
                result[code] = df

        return result
