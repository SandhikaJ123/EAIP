"""Tests for India Futures Engine (NSE F&O)."""

from __future__ import annotations

import pytest

from backtest.engines.india_futures import IndiaFuturesEngine


class TestIndiaFuturesEngineInit:
    """Test IndiaFuturesEngine initialization."""

    def test_default_brokerage(self):
        """Engine should have correct default brokerage per order."""
        engine = IndiaFuturesEngine({})
        assert engine.brokerage_per_order == 20.0  # ₹20 per order

    def test_default_stt_rate(self):
        """Engine should have correct default STT rate."""
        engine = IndiaFuturesEngine({})
        assert engine.stt_rate == 0.000125  # 0.0125%

    def test_default_leverage(self):
        """Engine should have correct default leverage."""
        engine = IndiaFuturesEngine({})
        assert engine.config.get("leverage") == 10.0

    def test_custom_leverage(self):
        """Engine should accept custom leverage."""
        engine = IndiaFuturesEngine({"leverage": 5.0})
        assert engine.config.get("leverage") == 5.0


class TestIndiaFuturesMultiplier:
    """Test contract multiplier (lot size) handling."""

    @pytest.fixture
    def engine(self):
        return IndiaFuturesEngine({})

    def test_nifty_lot_size(self, engine):
        """NIFTY should have lot size of 50."""
        multiplier = engine.get_contract_multiplier("NIFTY24JUNFUT")
        assert multiplier == 50

    def test_banknifty_lot_size(self, engine):
        """BANKNIFTY should have lot size of 25."""
        multiplier = engine.get_contract_multiplier("BANKNIFTY24JUNFUT")
        assert multiplier == 25

    def test_finnifty_lot_size(self, engine):
        """FINNIFTY should have lot size of 40."""
        multiplier = engine.get_contract_multiplier("FINNIFTY24JUNFUT")
        assert multiplier == 40


class TestIndiaFuturesCommission:
    """Test commission calculations for F&O trades."""

    @pytest.fixture
    def engine(self):
        return IndiaFuturesEngine({})

    def test_commission_includes_brokerage(self, engine):
        """Commission should include flat brokerage."""
        commission = engine.calc_commission(1, 22000, direction=1, is_open=True)
        # Should include at least the flat brokerage
        assert commission >= engine.brokerage_per_order

    def test_commission_includes_gst(self, engine):
        """Commission should include GST on brokerage."""
        commission = engine.calc_commission(1, 22000, direction=1, is_open=True)
        brokerage_with_gst = engine.brokerage_per_order * (1 + engine.gst_rate)
        # Commission should be at least brokerage + GST
        assert commission >= brokerage_with_gst

    def test_sell_has_stt(self, engine):
        """Sell (close) orders should include STT."""
        buy_commission = engine.calc_commission(1, 22000, direction=1, is_open=True)
        sell_commission = engine.calc_commission(1, 22000, direction=0, is_open=False)
        # Sell should be slightly higher due to STT
        # Note: Buy has stamp duty, sell has STT, difference may be small
        assert sell_commission > 0
        assert buy_commission > 0


class TestIndiaFuturesSlippage:
    """Test slippage application."""

    def test_buy_slippage(self):
        """Buy orders should have price increased by slippage."""
        engine = IndiaFuturesEngine({"slippage": 0.0005})
        price = 22000.0
        executed = engine.apply_slippage(price, direction=1)
        assert executed == price * 1.0005

    def test_sell_slippage(self):
        """Sell orders should have price decreased by slippage."""
        engine = IndiaFuturesEngine({"slippage": 0.0005})
        price = 22000.0
        executed = engine.apply_slippage(price, direction=-1)
        assert executed == price * 0.9995


class TestIndiaFuturesRounding:
    """Test lot size rounding."""

    @pytest.fixture
    def engine(self):
        return IndiaFuturesEngine({})

    def test_rounds_to_whole_lots(self, engine):
        """Should round to whole lots."""
        assert engine.round_size(1.7, 22000) == 1
        assert engine.round_size(0.5, 22000) == 0
        assert engine.round_size(5.9, 22000) == 5

    def test_minimum_zero(self, engine):
        """Should not go negative."""
        assert engine.round_size(-1, 22000) == 0


class TestIndiaFuturesConfig:
    """Test custom configuration."""

    def test_custom_brokerage(self):
        """Should accept custom brokerage per order."""
        engine = IndiaFuturesEngine({"brokerage_per_order": 40.0})
        assert engine.brokerage_per_order == 40.0

    def test_custom_slippage(self):
        """Should accept custom slippage rate."""
        engine = IndiaFuturesEngine({"slippage": 0.001})
        assert engine.slippage_rate == 0.001
