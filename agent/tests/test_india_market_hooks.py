"""Tests for Indian market symbol detection and engine selection."""

from __future__ import annotations

import pytest

from backtest.engines._market_hooks import (
    _detect_market,
    _is_india_equity,
    _is_india_fno,
    _is_mcx_commodity,
    _get_india_fno_spec,
    _get_mcx_spec,
)


class TestIndiaMarketDetection:
    """Test cases for Indian market symbol detection."""

    # ── NSE/BSE Equity ──

    @pytest.mark.parametrize(
        "symbol,expected",
        [
            ("RELIANCE.NS", "india_equity"),
            ("INFY.NS", "india_equity"),
            ("TCS.NS", "india_equity"),
            ("SBIN.NS", "india_equity"),
            ("M&M.NS", "india_equity"),  # Special character
            ("RELIANCE.BO", "india_equity"),
            ("500325.BO", "india_equity"),  # BSE code
        ],
    )
    def test_india_equity_detection(self, symbol: str, expected: str):
        """NSE (.NS) and BSE (.BO) symbols should detect as india_equity."""
        assert _detect_market(symbol) == expected

    @pytest.mark.parametrize(
        "symbol,expected",
        [
            ("RELIANCE.NS", True),
            ("INFY.BO", True),
            ("AAPL.US", False),
            ("700.HK", False),
            ("BTC-USDT", False),
        ],
    )
    def test_is_india_equity(self, symbol: str, expected: bool):
        """Test _is_india_equity helper."""
        assert _is_india_equity(symbol) == expected

    # ── NSE Futures ──

    @pytest.mark.parametrize(
        "symbol,expected",
        [
            ("NIFTY24JUNFUT", "india_futures"),
            ("BANKNIFTY24AUGFUT", "india_futures"),
            ("FINNIFTY24SEPFUT", "india_futures"),
            ("RELIANCE24JUNFUT", "india_futures"),
            ("SBIN24JULFUT", "india_futures"),
        ],
    )
    def test_india_futures_detection(self, symbol: str, expected: str):
        """NSE futures symbols should detect as india_futures."""
        assert _detect_market(symbol) == expected

    # ── NSE Options ──

    @pytest.mark.parametrize(
        "symbol,expected",
        [
            ("NIFTY24JUN22000CE", "india_options"),
            ("NIFTY24JUN21500PE", "india_options"),
            ("BANKNIFTY24AUG48000CE", "india_options"),
            ("BANKNIFTY24AUG47500PE", "india_options"),
            ("RELIANCE24JUN2500CE", "india_options"),
        ],
    )
    def test_india_options_detection(self, symbol: str, expected: str):
        """NSE options symbols should detect as india_options."""
        assert _detect_market(symbol) == expected

    @pytest.mark.parametrize(
        "symbol,expected",
        [
            ("NIFTY24JUNFUT", True),
            ("BANKNIFTY24AUG48000CE", True),
            ("RELIANCE24JUN2500PE", True),
            ("RELIANCE.NS", False),
            ("AAPL.US", False),
        ],
    )
    def test_is_india_fno(self, symbol: str, expected: bool):
        """Test _is_india_fno helper."""
        assert _is_india_fno(symbol) == expected

    # ── MCX Commodities ──

    @pytest.mark.parametrize(
        "symbol,expected",
        [
            ("GOLDM24JUN", "mcx_commodity"),
            ("GOLD24JUL", "mcx_commodity"),
            ("SILVERM24AUG", "mcx_commodity"),
            ("CRUDEOIL24JUL", "mcx_commodity"),
            ("NATURALGAS24SEP", "mcx_commodity"),
            ("COPPER24OCT", "mcx_commodity"),
        ],
    )
    def test_mcx_commodity_detection(self, symbol: str, expected: str):
        """MCX commodity symbols should detect as mcx_commodity."""
        assert _detect_market(symbol) == expected

    @pytest.mark.parametrize(
        "symbol,expected",
        [
            ("GOLDM24JUN", True),
            ("CRUDEOIL24JUL", True),
            ("RELIANCE.NS", False),
            ("NIFTY24JUNFUT", False),
        ],
    )
    def test_is_mcx_commodity(self, symbol: str, expected: bool):
        """Test _is_mcx_commodity helper."""
        assert _is_mcx_commodity(symbol) == expected

    # ── Non-Indian Markets (Negative Tests) ──

    @pytest.mark.parametrize(
        "symbol,expected",
        [
            ("AAPL.US", "us_equity"),
            ("700.HK", "hk_equity"),
            ("000001.SZ", "a_share"),
            ("600000.SH", "a_share"),
            ("BTC-USDT", "crypto"),
            ("ETH/USDT", "crypto"),
            ("IF2406.CFFEX", "futures"),
            ("EUR/USD", "forex"),
        ],
    )
    def test_non_india_markets(self, symbol: str, expected: str):
        """Non-Indian symbols should detect correctly."""
        assert _detect_market(symbol) == expected


class TestIndiaFNOSpecs:
    """Test cases for F&O product specifications."""

    def test_nifty_spec(self):
        """NIFTY futures should have correct lot size."""
        spec = _get_india_fno_spec("NIFTY24JUNFUT")
        assert spec["lot_size"] == 50
        assert spec["tick"] == 0.05
        assert spec["expiry_day"] == "thursday"

    def test_banknifty_spec(self):
        """BANKNIFTY futures should have correct lot size."""
        spec = _get_india_fno_spec("BANKNIFTY24AUGFUT")
        assert spec["lot_size"] == 25
        assert spec["expiry_day"] == "wednesday"

    def test_finnifty_spec(self):
        """FINNIFTY should have correct lot size."""
        spec = _get_india_fno_spec("FINNIFTY24SEPFUT")
        assert spec["lot_size"] == 40
        assert spec["expiry_day"] == "tuesday"

    def test_stock_fno_default(self):
        """Stock F&O should use default spec."""
        spec = _get_india_fno_spec("RELIANCE24JUNFUT")
        assert spec["lot_size"] == 1
        assert spec["expiry_day"] == "thursday"


class TestMCXSpecs:
    """Test cases for MCX commodity specifications."""

    def test_gold_spec(self):
        """GOLD should have correct lot size (1 kg)."""
        spec = _get_mcx_spec("GOLD24JUL")
        assert spec["lot_size"] == 1
        assert spec["unit"] == "kg"

    def test_goldm_spec(self):
        """GOLDM (mini) should have 100g lot size."""
        spec = _get_mcx_spec("GOLDM24JUN")
        assert spec["lot_size"] == 0.1
        assert spec["unit"] == "kg"

    def test_crudeoil_spec(self):
        """CRUDEOIL should have 100 bbl lot size."""
        spec = _get_mcx_spec("CRUDEOIL24JUL")
        assert spec["lot_size"] == 100
        assert spec["unit"] == "bbl"

    def test_silver_spec(self):
        """SILVER should have correct lot size."""
        spec = _get_mcx_spec("SILVER24AUG")
        assert spec["lot_size"] == 30
        assert spec["unit"] == "kg"
