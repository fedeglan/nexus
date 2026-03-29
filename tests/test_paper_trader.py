"""
Unit tests for the paper trading simulator.
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../src"))

import time
import pytest
from bot.paper_trader import PaperTrader, PendingTrade


class TestPaperTrader:
    def setup_method(self):
        self.trader = PaperTrader(slippage_pct=0.005)

    def _make_trade(self, direction="UP", entry_price=50000.0, resolve_seconds=0.01):
        return self.trader.enter_trade(
            trade_id=1,
            symbol="BTC",
            direction=direction,
            size_usdc=10.0,
            market_mid=0.50,
            win_prob=0.75,
            current_price=entry_price,
            contract_minutes=15,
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

    def test_winning_trade_increases_balance(self):
        recorded = []
        trade = self.trader.enter_trade(
            trade_id=1,
            symbol="BTC",
            direction="UP",
            size_usdc=10.0,
            market_mid=0.50,
            win_prob=0.75,
            current_price=50000.0,
            contract_minutes=15,
        )
        # Force immediate resolution by setting resolve_at in the past
        trade.resolve_at = time.time() - 1
        # Price went UP — should be a win
        current_prices = {"BTC": 50500.0, "ETH": 3000.0}
        self.trader.resolve_pending(current_prices, recorded.append)
        assert len(recorded) == 1
        assert recorded[0].win is True
        assert recorded[0].pnl > 0

    def test_losing_trade_reduces_balance(self):
        recorded = []
        trade = self.trader.enter_trade(
            trade_id=2,
            symbol="BTC",
            direction="UP",
            size_usdc=10.0,
            market_mid=0.50,
            win_prob=0.75,
            current_price=50000.0,
            contract_minutes=15,
        )
        trade.resolve_at = time.time() - 1
        # Price went DOWN — UP trade loses
        current_prices = {"BTC": 49500.0, "ETH": 3000.0}
        self.trader.resolve_pending(current_prices, recorded.append)
        assert len(recorded) == 1
        assert recorded[0].win is False
        assert recorded[0].pnl < 0
        assert abs(recorded[0].pnl) == pytest.approx(10.0, abs=0.01)

    def test_pending_trades_not_resolved_before_time(self):
        recorded = []
        self.trader.enter_trade(
            trade_id=3,
            symbol="BTC",
            direction="UP",
            size_usdc=10.0,
            market_mid=0.50,
            win_prob=0.75,
            current_price=50000.0,
            contract_minutes=15,  # 15 minutes in the future
        )
        current_prices = {"BTC": 51000.0}
        self.trader.resolve_pending(current_prices, recorded.append)
        assert len(recorded) == 0
        assert self.trader.open_count == 1

    def test_win_rate_tracking_via_state(self, tmp_path):
        """Verify that multiple wins are recorded correctly."""
        import bot.state as state_module
        original = state_module.DATA_FILE
        state_module.DATA_FILE = str(tmp_path / "trades.json")
        from bot.state import StateManager
        mgr = StateManager()

        for i in range(5):
            trade = self.trader.enter_trade(
                trade_id=i + 1,
                symbol="BTC",
                direction="UP",
                size_usdc=5.0,
                market_mid=0.50,
                win_prob=1.0,
                current_price=50000.0,
                contract_minutes=15,
            )
            trade.resolve_at = time.time() - 1
            # Force big price increase → guaranteed UP win
            self.trader.resolve_pending({"BTC": 55000.0}, mgr.record_trade)

        s = mgr.get()
        state_module.DATA_FILE = original
        assert s.wins == 5
        assert s.total_trades == 5
        assert s.win_rate == 100.0

    def test_down_trade_wins_when_price_drops(self):
        recorded = []
        trade = self.trader.enter_trade(
            trade_id=10,
            symbol="ETH",
            direction="DOWN",
            size_usdc=10.0,
            market_mid=0.50,
            win_prob=0.75,
            current_price=3000.0,
            contract_minutes=15,
        )
        trade.resolve_at = time.time() - 1
        # Price dropped → DOWN trade wins
        current_prices = {"BTC": 50000.0, "ETH": 2940.0}
        self.trader.resolve_pending(current_prices, recorded.append)
        assert recorded[0].win is True

    def test_pnl_magnitude_correct(self):
        """PnL on a win = size * (1/entry_prob - 1)."""
        recorded = []
        trade = self.trader.enter_trade(
            trade_id=99,
            symbol="BTC",
            direction="UP",
            size_usdc=100.0,
            market_mid=0.50,
            win_prob=1.0,
            current_price=50000.0,
            contract_minutes=15,
        )
        trade.resolve_at = time.time() - 1
        self.trader.resolve_pending({"BTC": 55000.0}, recorded.append)
        assert recorded[0].win is True
        expected_pnl = 100.0 * (1.0 / trade.entry_prob - 1.0)
        assert abs(recorded[0].pnl - expected_pnl) < 0.01
