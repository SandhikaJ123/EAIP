"""Tests for India market data loader (NSEpy/jugaad/yfinance)."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd
import pytest

from backtest.loaders.india_loader import (
    DataLoader,
    _fetch_nse_equity_nsepy,
    _fetch_yfinance,
    _is_india_equity,
    _is_nse_fno,
    _is_mcx,
    _strip_suffix,
    _parse_fno_symbol,
)


class TestSymbolDetectionHelpers:
    """Test cases for symbol detection helpers."""

    def test_nse_equity_detection(self):
        """Should detect NSE equity symbols."""
        assert _is_india_equity("RELIANCE.NS") is True
        assert _is_india_equity("INFY.NS") is True
        assert _is_india_equity("TCS.BO") is True  # BSE also Indian equity

    def test_bse_equity_detection(self):
        """Should detect BSE equity symbols."""
        assert _is_india_equity("500325.BO") is True
        assert _is_india_equity("RELIANCE.BO") is True

    def test_non_indian_equity(self):
        """Should not detect non-Indian symbols."""
        assert _is_india_equity("AAPL.US") is False
        assert _is_india_equity("700.HK") is False

    def test_strip_suffix(self):
        """Should strip exchange suffix from symbols."""
        assert _strip_suffix("RELIANCE.NS") == "RELIANCE"
        assert _strip_suffix("INFY.BO") == "INFY"
        assert _strip_suffix("NIFTY24JUNFUT") == "NIFTY24JUNFUT"


class TestFNODetection:
    """Test F&O symbol detection."""

    def test_index_futures(self):
        """Should detect index futures."""
        assert _is_nse_fno("NIFTY24JUNFUT") is True
        assert _is_nse_fno("BANKNIFTY24AUGFUT") is True
        assert _is_nse_fno("FINNIFTY24SEPFUT") is True

    def test_index_options(self):
        """Should detect index options."""
        assert _is_nse_fno("NIFTY24JUN22000CE") is True
        assert _is_nse_fno("BANKNIFTY24AUG48000PE") is True

    def test_stock_fno(self):
        """Should detect stock futures and options."""
        assert _is_nse_fno("RELIANCE24JUNFUT") is True
        assert _is_nse_fno("SBIN24JUL2500CE") is True

    def test_non_fno(self):
        """Should not detect non-F&O symbols."""
        assert _is_nse_fno("RELIANCE.NS") is False
        assert _is_nse_fno("AAPL.US") is False


class TestMCXDetection:
    """Test MCX commodity detection."""

    def test_gold_products(self):
        """Should detect gold products."""
        assert _is_mcx("GOLD24JUL") is True
        assert _is_mcx("GOLDM24JUN") is True
        assert _is_mcx("GOLDPETAL24AUG") is True

    def test_other_commodities(self):
        """Should detect other MCX commodities."""
        assert _is_mcx("CRUDEOIL24JUL") is True
        assert _is_mcx("SILVER24AUG") is True
        assert _is_mcx("NATURALGAS24SEP") is True

    def test_non_mcx(self):
        """Should not detect non-MCX symbols."""
        assert _is_mcx("RELIANCE.NS") is False
        assert _is_mcx("NIFTY24JUNFUT") is False


class TestFNOSymbolParsing:
    """Test F&O symbol parsing."""

    def test_parse_index_future(self):
        """Should parse index futures."""
        parsed = _parse_fno_symbol("NIFTY24JUNFUT")
        assert parsed["underlying"] == "NIFTY"
        assert parsed["expiry_year"] == 2024
        assert parsed["expiry_month"] == "JUN"
        assert parsed["is_future"] is True

    def test_parse_index_option(self):
        """Should parse index options."""
        parsed = _parse_fno_symbol("NIFTY24JUN22000CE")
        assert parsed["underlying"] == "NIFTY"
        assert parsed["strike"] == 22000.0
        assert parsed["option_type"] == "CE"
        assert parsed["is_option"] is True

    def test_parse_put_option(self):
        """Should parse put options."""
        parsed = _parse_fno_symbol("BANKNIFTY24AUG48000PE")
        assert parsed["underlying"] == "BANKNIFTY"
        assert parsed["option_type"] == "PE"


class TestDataLoaderInit:
    """Test DataLoader initialization."""

    def test_loader_name(self):
        """Loader should have correct name."""
        loader = DataLoader()
        assert loader.name == "india"

    def test_supported_markets(self):
        """Loader should support all Indian markets."""
        loader = DataLoader()
        assert "india_equity" in loader.markets
        assert "india_futures" in loader.markets
        assert "india_options" in loader.markets
        assert "mcx_commodity" in loader.markets

    def test_no_auth_required(self):
        """Loader should not require authentication."""
        loader = DataLoader()
        assert loader.requires_auth is False


class TestNSEpyFetcher:
    """Test NSEpy equity data fetching."""

    def test_nsepy_import_failure(self):
        """Should return empty DataFrame if nsepy not installed."""
        with patch.dict("sys.modules", {"nsepy": None}):
            result = _fetch_nse_equity_nsepy("RELIANCE", "2024-01-01", "2024-01-05")
            assert isinstance(result, pd.DataFrame)
            assert result.empty


class TestYFinanceFetcher:
    """Test yfinance data fetching for Indian markets."""

    def test_yfinance_returns_dataframe(self):
        """yfinance fetch should return a DataFrame."""
        # Integration test - actually calls yfinance (may be slow/flaky)
        # Using a simple symbol that should always work
        result = _fetch_yfinance("RELIANCE.NS", "2024-01-01", "2024-01-10")
        assert isinstance(result, pd.DataFrame)


class TestDataLoaderFetch:
    """Test DataLoader fetch method."""

    @patch("backtest.loaders.india_loader._fetch_yfinance")
    @patch("backtest.loaders.india_loader._fetch_nse_equity_jugaad")
    @patch("backtest.loaders.india_loader._fetch_nse_equity_nsepy")
    def test_fetch_with_fallback(self, mock_nsepy, mock_jugaad, mock_yf):
        """Should fall back through sources until data found."""
        mock_nsepy.return_value = pd.DataFrame()  # nsepy fails
        mock_jugaad.return_value = pd.DataFrame()  # jugaad fails
        mock_yf.return_value = pd.DataFrame({
            "open": [100.0],
            "high": [105.0],
            "low": [99.0],
            "close": [104.0],
            "volume": [1000],
        }, index=pd.DatetimeIndex(["2024-01-01"]))

        loader = DataLoader()
        result = loader.fetch(["RELIANCE.NS"], "2024-01-01", "2024-01-05")

        assert "RELIANCE.NS" in result
        mock_nsepy.assert_called_once()
        mock_jugaad.assert_called_once()
        mock_yf.assert_called_once()

    def test_fetch_unknown_symbol(self):
        """Should return empty DataFrame for unknown symbols."""
        loader = DataLoader()
        result = loader.fetch(["UNKNOWN_XYZ"], "2024-01-01", "2024-01-05")

        assert "UNKNOWN_XYZ" in result
        assert result["UNKNOWN_XYZ"].empty
