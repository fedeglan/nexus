"""
Unit tests for the paper trading simulator.

Tests exercise the current PaperTrader API:
  - enter_trade() adds to pending with slippage
  - resolve_pending(record_trade_fn) exits after hold period using CLOB exit prices
  - PnL = size_usdc * (exit_mid / entry_prob - 1)
"""
import time
from unittest.mock import patch

import pytest
from bot.paper_trader import PaperTrader, PendingTrade, _MIN_HOLD_S, _MAX_HOLD_S


class TestPaperTrader:
    def setup_method(self):
        self.trader = PaperTrader(slippage_pct=0.005)

    def _make_trade(self, direction="UP", current_price=50000.0):
        return self.trader.enter_trade(
            trade_id=1,
            symbol="BTC",
            direction=direction,
            size_usdc=10.0,
            market_mid=0.50,
            win_prob=0.75,
            current_price=current_price,
        )

    def test_enter_trade_adds_to_pending(self):
        self._make_trade()
        assert self.trader.open_count == 1

    def test_entry_prob_includes_slippage(self):
        trade = self._make_trade()
        assert trade.entry_prob >= 0.50  # slippage increases cost

    def test_entry_prob_bounded(self):
        for _ in range(20):
            trade = self._make_trade()
            assert 0 < trade.entry_prob < 1.0

    def test_has_open_trade_detected(self):
        self._make_trade(direction="UP")
        assert self.trader.has_open_trade("BTC", "UP")
        assert not self.trader.has_open_trade("BTC", "DOWN")
        assert not self.trader.has_open_trade("ETH", "UP")

    def test_open_count_zero_initially(self):
        fresh = PaperTrader()
        assert fresh.open_count == 0

    def test_trade_not_resolved_before_min_hold(self):
        """Trades should stay open until _MIN_HOLD_S elapses."""
        recorded = []
        self._make_trade()
        # Don't manipulate time — trade was just created, hold period not met
        with patch("bot.pricing.get_exit_mid", return_value=0.55):
            self.trader.resolve_pending(recorded.append)
        assert len(recorded) == 0
        assert self.trader.open_count == 1

    def test_trade_resolved_after_min_hold(self):
        """Trades should resolve once min hold time passes."""
        recorded = []
        trade = self._make_trade()
        # Simulate min hold time elapsed
        trade.entered_at = time.time() - _MIN_HOLD_S - 1

        with patch("bot.pricing.get_exit_mid", return_value=0.55):
            self.trader.resolve_pending(recorded.append)
        assert len(recorded) == 1
        assert self.trader.open_count == 0

    def test_winning_trade_positive_pnl(self):
        """Exit mid > entry prob → positive PnL."""
        recorded = []
        trade = self._make_trade(direction="UP")
        trade.entered_at = time.time() - _MIN_HOLD_S - 1

        # Exit price higher than entry → win
        exit_mid = trade.entry_prob + 0.05
        with patch("bot.pricing.get_exit_mid", return_value=exit_mid):
            self.trader.resolve_pending(recorded.append)

        assert len(recorded) == 1
        assert recorded[0].win is True
        assert recorded[0].pnl > 0

    def test_losing_trade_negative_pnl(self):
        """Exit mid < entry prob → negative PnL."""
        recorded = []
        trade = self._make_trade(direction="UP")
        trade.entered_at = time.time() - _MIN_HOLD_S - 1

        # Exit price lower than entry → loss
        exit_mid = trade.entry_prob - 0.05
        with patch("bot.pricing.get_exit_mid", return_value=exit_mid):
            self.trader.resolve_pending(recorded.append)

        assert len(recorded) == 1
        assert recorded[0].win is False
        assert recorded[0].pnl < 0

    def test_pnl_magnitude_correct(self):
        """PnL = size_usdc * (slipped_exit / entry_prob - 1), with exit slippage."""
        recorded = []
        trade = self.trader.enter_trade(
            trade_id=99,
            symbol="BTC",
            direction="UP",
            size_usdc=100.0,
            market_mid=0.50,
            win_prob=1.0,
            current_price=50000.0,
        )
        trade.entered_at = time.time() - _MIN_HOLD_S - 1
        exit_mid = 0.55

        with patch("bot.pricing.get_exit_mid", return_value=exit_mid):
            self.trader.resolve_pending(recorded.append)

        # Exit slippage (0 to 0.5%) reduces the exit price from exit_mid.
        # PnL must be <= the zero-slippage maximum and >= the max-slippage minimum.
        max_pnl = 100.0 * (exit_mid / trade.entry_prob - 1.0)
        min_exit = exit_mid - self.trader._slippage
        min_pnl = 100.0 * (min_exit / trade.entry_prob - 1.0)
        assert min_pnl <= recorded[0].pnl <= max_pnl + 0.01

    def test_max_hold_forces_exit(self):
        """Trades should force-exit at _MAX_HOLD_S even without CLOB data."""
        recorded = []
        trade = self._make_trade()
        trade.entered_at = time.time() - _MAX_HOLD_S - 1

        # No CLOB data → exits flat at entry_prob
        with patch("bot.pricing.get_exit_mid", return_value=None):
            self.trader.resolve_pending(recorded.append)

        assert len(recorded) == 1
        assert self.trader.open_count == 0

    def test_holds_when_no_exit_data_before_max(self):
        """If CLOB returns None before max hold, keep holding."""
        recorded = []
        trade = self._make_trade()
        trade.entered_at = time.time() - _MIN_HOLD_S - 1

        with patch("bot.pricing.get_exit_mid", return_value=None):
            self.trader.resolve_pending(recorded.append)

        assert len(recorded) == 0
        assert self.trader.open_count == 1

    def test_down_trade_uses_correct_direction(self):
        """DOWN trades work the same — PnL depends on exit/entry ratio."""
        recorded = []
        trade = self.trader.enter_trade(
            trade_id=10,
            symbol="ETH",
            direction="DOWN",
            size_usdc=10.0,
            market_mid=0.50,
            win_prob=0.75,
            current_price=3000.0,
        )
        trade.entered_at = time.time() - _MIN_HOLD_S - 1

        # Exit mid higher than entry → win (bought DOWN at 0.50+slip, now 0.58)
        with patch("bot.pricing.get_exit_mid", return_value=0.58):
            self.trader.resolve_pending(recorded.append)

        assert recorded[0].win is True
        assert recorded[0].direction == "DOWN"
