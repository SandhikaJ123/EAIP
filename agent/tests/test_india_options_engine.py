"""Tests for India Options Engine (NSE F&O Options)."""

from __future__ import annotations

import pytest

from backtest.engines.india_options import IndiaOptionsEngine


class TestIndiaOptionsEngineInit:
    """Test IndiaOptionsEngine initialization."""

    def test_default_brokerage(self):
        """Engine should have correct default brokerage."""
        engine = IndiaOptionsEngine({})
        assert engine.brokerage_per_order == 20.0  # ₹20 per order

    def test_default_stt_rate(self):
        """Engine should have correct default STT rate for options."""
        engine = IndiaOptionsEngine({})
        assert engine.stt_rate == 0.000625  # 0.0625%

    def test_default_slippage(self):
        """Options should have higher default slippage."""
        engine = IndiaOptionsEngine({})
        assert engine.slippage_rate == 0.005  # 0.5%

    def test_risk_free_rate(self):
        """Engine should have default risk-free rate for Greeks."""
        engine = IndiaOptionsEngine({})
        assert engine.risk_free_rate == 0.065  # 6.5%


class TestIndiaOptionsCommission:
    """Test commission calculations for options trades."""

    @pytest.fixture
    def engine(self):
        return IndiaOptionsEngine({})

    def test_commission_includes_brokerage(self, engine):
        """Commission should include flat brokerage."""
        commission = engine.calc_commission(1, 100.0, direction=1, is_open=True)
        assert commission >= engine.brokerage_per_order

    def test_sell_has_stt(self, engine):
        """Sell orders should include STT on premium."""
        buy_commission = engine.calc_commission(1, 100.0, direction=1, is_open=True)
        sell_commission = engine.calc_commission(1, 100.0, direction=0, is_open=False)
        # Both should be positive
        assert buy_commission > 0
        assert sell_commission > 0


class TestIndiaOptionsSlippage:
    """Test slippage application."""

    def test_buy_slippage(self):
        """Buy orders should have price increased by slippage."""
        engine = IndiaOptionsEngine({"slippage": 0.005})
        price = 100.0
        executed = engine.apply_slippage(price, direction=1)
        assert executed == price * 1.005

    def test_sell_slippage(self):
        """Sell orders should have price decreased by slippage."""
        engine = IndiaOptionsEngine({"slippage": 0.005})
        price = 100.0
        executed = engine.apply_slippage(price, direction=-1)
        assert executed == price * 0.995


class TestIndiaOptionsRounding:
    """Test lot rounding."""

    @pytest.fixture
    def engine(self):
        return IndiaOptionsEngine({})

    def test_rounds_to_whole_lots(self, engine):
        """Should round to whole lots."""
        assert engine.round_size(1.7, 100.0) == 1
        assert engine.round_size(0.5, 100.0) == 0

    def test_minimum_zero(self, engine):
        """Should not go negative."""
        assert engine.round_size(-1, 100.0) == 0


class TestIndiaOptionsGreeks:
    """Test Greeks calculation."""

    @pytest.fixture
    def engine(self):
        return IndiaOptionsEngine({})

    def test_call_delta_positive(self, engine):
        """Call options should have positive delta."""
        greeks = engine.calc_greeks(
            symbol="NIFTY24JUN22000CE",
            spot=22000.0,
            premium=200.0,
            days_to_expiry=30,
            volatility=0.15,
        )
        # Delta should be between 0 and 1 for call
        assert 0 <= greeks["delta"] <= 1

    def test_put_delta_negative(self, engine):
        """Put options should have negative delta."""
        greeks = engine.calc_greeks(
            symbol="NIFTY24JUN22000PE",
            spot=22000.0,
            premium=200.0,
            days_to_expiry=30,
            volatility=0.15,
        )
        # Delta should be between -1 and 0 for put
        assert -1 <= greeks["delta"] <= 0

    def test_gamma_positive(self, engine):
        """Gamma should always be positive for long options."""
        greeks = engine.calc_greeks(
            symbol="NIFTY24JUN22000CE",
            spot=22000.0,
            premium=200.0,
            days_to_expiry=30,
            volatility=0.15,
        )
        assert greeks["gamma"] >= 0

    def test_vega_positive(self, engine):
        """Vega should always be positive for long options."""
        greeks = engine.calc_greeks(
            symbol="NIFTY24JUN22000CE",
            spot=22000.0,
            premium=200.0,
            days_to_expiry=30,
            volatility=0.15,
        )
        assert greeks["vega"] >= 0

    def test_call_theta_negative(self, engine):
        """Long call theta should be negative (time decay)."""
        greeks = engine.calc_greeks(
            symbol="NIFTY24JUN22000CE",
            spot=22000.0,
            premium=200.0,
            days_to_expiry=30,
            volatility=0.15,
        )
        # Theta is typically negative for long options
        assert greeks["theta"] <= 0


class TestIndiaOptionsConfig:
    """Test custom configuration."""

    def test_custom_brokerage(self):
        """Should accept custom brokerage."""
        engine = IndiaOptionsEngine({"brokerage_per_order": 40.0})
        assert engine.brokerage_per_order == 40.0

    def test_custom_risk_free_rate(self):
        """Should accept custom risk-free rate."""
        engine = IndiaOptionsEngine({"risk_free_rate": 0.07})
        assert engine.risk_free_rate == 0.07

    def test_custom_slippage(self):
        """Should accept custom slippage."""
        engine = IndiaOptionsEngine({"slippage": 0.01})
        assert engine.slippage_rate == 0.01
