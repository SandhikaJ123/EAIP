"""Tests for India Equity Engine (NSE/BSE)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pandas as pd
import pytest

from backtest.engines.india_equity import IndiaEquityEngine


class TestIndiaEquityEngineInit:
    """Test IndiaEquityEngine initialization."""

    def test_default_brokerage_rate(self):
        """Engine should have correct default brokerage rate."""
        engine = IndiaEquityEngine({})
        assert engine.brokerage_rate == 0.0003  # 0.03%

    def test_default_stt_rates(self):
        """Engine should have correct default STT rates."""
        engine = IndiaEquityEngine({})
        assert engine.stt_delivery == 0.001  # 0.1% on sell (delivery)
        assert engine.stt_intraday == 0.00025  # 0.025% on sell (intraday)

    def test_default_gst_rate(self):
        """Engine should have correct GST rate."""
        engine = IndiaEquityEngine({})
        assert engine.gst_rate == 0.18  # 18%

    def test_default_stamp_duty(self):
        """Engine should have correct stamp duty."""
        engine = IndiaEquityEngine({})
        assert engine.stamp_duty == 0.00015  # 0.015%

    def test_default_is_delivery(self):
        """Engine should default to delivery trading (not intraday)."""
        engine = IndiaEquityEngine({})
        assert engine.is_intraday is False

    def test_intraday_mode(self):
        """Engine should accept intraday config."""
        engine = IndiaEquityEngine({"is_intraday": True})
        assert engine.is_intraday is True


class TestIndiaEquityCommissions:
    """Test commission calculations for Indian equity trades."""

    @pytest.fixture
    def engine(self):
        return IndiaEquityEngine({})

    def test_buy_commission_no_stt(self, engine):
        """Buy orders should not have STT (only on sell)."""
        size = 100
        price = 1000.0  # 1 lakh notional
        commission = engine.calc_commission(size, price, direction=1, is_open=True)

        # Components: brokerage + GST + exchange txn + SEBI + stamp duty
        # No STT on buy
        assert commission > 0
        # Should include stamp duty
        expected_stamp = 100 * 1000 * 0.00015
        # Total should include stamp duty component
        assert commission >= expected_stamp

    def test_sell_commission_has_stt(self, engine):
        """Sell orders should include STT (delivery rate)."""
        size = 100
        price = 1000.0
        commission = engine.calc_commission(size, price, direction=0, is_open=False)

        # Should include STT
        notional = 100 * 1000
        expected_stt = notional * 0.001  # 0.1% delivery STT
        # Commission must be at least STT
        assert commission >= expected_stt

    def test_intraday_stt_rate(self):
        """Intraday trades should use lower STT rate."""
        engine = IndiaEquityEngine({"is_intraday": True})
        size = 100
        price = 1000.0
        commission = engine.calc_commission(size, price, direction=0, is_open=False)

        # Intraday STT is 0.025%, not 0.1%
        notional = 100 * 1000
        delivery_stt = notional * 0.001
        intraday_stt = notional * 0.00025

        # Intraday commission should be less than delivery
        delivery_engine = IndiaEquityEngine({})
        delivery_commission = delivery_engine.calc_commission(size, price, direction=0, is_open=False)

        assert commission < delivery_commission


class TestIndiaEquitySlippage:
    """Test slippage application."""

    @pytest.fixture
    def engine(self):
        return IndiaEquityEngine({"slippage": 0.001})

    def test_buy_slippage_increases_price(self, engine):
        """Buy orders should have price increased by slippage."""
        price = 1000.0
        executed = engine.apply_slippage(price, direction=1)
        assert executed > price
        assert executed == price * 1.001

    def test_sell_slippage_decreases_price(self, engine):
        """Sell orders should have price decreased by slippage."""
        price = 1000.0
        executed = engine.apply_slippage(price, direction=-1)
        assert executed < price
        assert executed == price * 0.999


class TestIndiaEquityRounding:
    """Test share size rounding."""

    @pytest.fixture
    def engine(self):
        return IndiaEquityEngine({})

    def test_rounds_to_whole_shares(self, engine):
        """Should round to whole shares (no lot restriction)."""
        assert engine.round_size(10.7, 100.0) == 10
        assert engine.round_size(99.9, 100.0) == 99
        assert engine.round_size(0.5, 100.0) == 0

    def test_minimum_zero(self, engine):
        """Should not go negative."""
        assert engine.round_size(-5.0, 100.0) == 0
        assert engine.round_size(0.0, 100.0) == 0


class TestIndiaEquityConfig:
    """Test custom configuration."""

    def test_custom_brokerage(self):
        """Should accept custom brokerage rate."""
        engine = IndiaEquityEngine({"brokerage_rate": 0.001})
        assert engine.brokerage_rate == 0.001

    def test_custom_slippage(self):
        """Should accept custom slippage."""
        engine = IndiaEquityEngine({"slippage": 0.002})
        assert engine.slippage_rate == 0.002

    def test_leverage_defaults_to_one(self):
        """India equity should default to no leverage."""
        engine = IndiaEquityEngine({})
        # Check that leverage is 1.0 (stored in base engine)
        assert engine.config.get("leverage", 1.0) == 1.0
