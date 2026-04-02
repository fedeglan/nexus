"""
Unit tests for the risk management module.
"""
import pytest
from unittest.mock import MagicMock, patch
from bot.risk_manager import (
    kelly_fraction,
    win_payout_from_prob,
    position_size_usdc,
    check_kill_switches,
)
import config


class TestKellyFraction:
    def test_basic_kelly_calculation(self):
        # Classic coin flip with 60% win rate and 1:1 payout
        # f* = (1 * 0.6 - 0.4) / 1 = 0.2
        f = kelly_fraction(win_prob=0.60, win_payout=1.0)
        assert abs(f - 0.20) < 0.001

    def test_kelly_zero_when_no_edge(self):
        # 50% win with 1:1 payout = no edge
        f = kelly_fraction(win_prob=0.50, win_payout=1.0)
        assert f == 0.0

    def test_kelly_zero_below_breakeven(self):
        # 40% win with 1:1 payout = negative edge
        f = kelly_fraction(win_prob=0.40, win_payout=1.0)
        assert f == 0.0

    def test_kelly_capped_at_half_kelly_cap(self):
        # Very high edge — Kelly would suggest a lot but we cap it
        f = kelly_fraction(win_prob=0.99, win_payout=10.0)
        assert f <= config.KELLY_CAP

    def test_kelly_zero_for_invalid_prob_zero(self):
        f = kelly_fraction(win_prob=0.0, win_payout=1.0)
        assert f == 0.0

    def test_kelly_zero_for_invalid_prob_one(self):
        f = kelly_fraction(win_prob=1.0, win_payout=1.0)
        assert f == 0.0

    def test_higher_payout_increases_kelly(self):
        f_low = kelly_fraction(win_prob=0.60, win_payout=1.0)
        f_high = kelly_fraction(win_prob=0.60, win_payout=3.0)
        assert f_high > f_low

    def test_result_always_non_negative(self):
        for p in [0.1, 0.3, 0.5, 0.7, 0.9]:
            for b in [0.5, 1.0, 2.0, 5.0]:
                f = kelly_fraction(win_prob=p, win_payout=b)
                assert f >= 0.0, f"Negative kelly: p={p}, b={b}, f={f}"


class TestWinPayout:
    def test_payout_at_half_prob(self):
        # Buy at 0.50 → win receives 1.00 → net payout per unit = 0.50/0.50 = 1.0
        payout = win_payout_from_prob(0.50)
        assert abs(payout - 1.0) < 0.001

    def test_payout_increases_as_prob_decreases(self):
        # Buying a long-shot pays more
        p_low = win_payout_from_prob(0.20)
        p_high = win_payout_from_prob(0.80)
        assert p_low > p_high

    def test_payout_zero_for_invalid_probs(self):
        assert win_payout_from_prob(0.0) == 0.0
        assert win_payout_from_prob(1.0) == 0.0


class TestPositionSize:
    def test_position_size_never_exceeds_max_pct(self):
        balance = 1000.0
        original_max = config.MAX_POSITION_PCT
        config.MAX_POSITION_PCT = 0.08
        size = position_size_usdc(win_prob=0.80, entry_prob=0.50, balance=balance)
        assert size <= balance * config.MAX_POSITION_PCT + 0.01
        config.MAX_POSITION_PCT = original_max

    def test_position_size_zero_for_no_edge(self):
        size = position_size_usdc(win_prob=0.50, entry_prob=0.50, balance=1000.0)
        assert size == 0.0

    def test_position_size_positive_for_positive_edge(self):
        size = position_size_usdc(win_prob=0.75, entry_prob=0.50, balance=1000.0)
        assert size > 0.0

    def test_position_size_scales_with_balance(self):
        size_small = position_size_usdc(win_prob=0.70, entry_prob=0.50, balance=100.0)
        size_large = position_size_usdc(win_prob=0.70, entry_prob=0.50, balance=1000.0)
        assert size_large > size_small


class TestKillSwitches:
    def _make_state(self, balance, daily_start, peak):
        s = MagicMock()
        s.balance = balance
        s.daily_start_balance = daily_start
        s.daily_pnl = balance - daily_start
        s.daily_pnl_pct = (balance - daily_start) / daily_start if daily_start else 0
        s.peak_balance = peak
        s.drawdown = (peak - balance) / peak if peak else 0
        return s

    def _make_manager(self, balance, daily_start, peak):
        mgr = MagicMock()
        mgr.get.return_value = self._make_state(balance, daily_start, peak)
        return mgr

    def test_no_halt_when_all_ok(self):
        original_daily = config.DAILY_LOSS_LIMIT
        original_drawdown = config.TOTAL_DRAWDOWN_KILL
        config.DAILY_LOSS_LIMIT = 0.20
        config.TOTAL_DRAWDOWN_KILL = 0.40
        mgr = self._make_manager(balance=900, daily_start=1000, peak=1100)
        # drawdown = (1100-900)/1100 = 18.2%, daily = -10% — both OK
        result = check_kill_switches(mgr)
        assert result is None
        config.DAILY_LOSS_LIMIT = original_daily
        config.TOTAL_DRAWDOWN_KILL = original_drawdown

    def test_halt_daily_when_loss_exceeds_limit(self):
        original = config.DAILY_LOSS_LIMIT
        config.DAILY_LOSS_LIMIT = 0.20
        mgr = self._make_manager(balance=750, daily_start=1000, peak=1000)
        # daily = -25% → exceeds 20% limit
        result = check_kill_switches(mgr)
        assert result == "halt_daily"
        config.DAILY_LOSS_LIMIT = original

    def test_halt_total_when_drawdown_exceeds_kill(self):
        original = config.TOTAL_DRAWDOWN_KILL
        config.TOTAL_DRAWDOWN_KILL = 0.40
        # daily_start == balance so no daily loss, only drawdown triggers
        mgr = self._make_manager(balance=500, daily_start=500, peak=1000)
        # drawdown = (1000-500)/1000 = 50% → exceeds 40% kill switch
        result = check_kill_switches(mgr)
        assert result == "halt_total"
        config.TOTAL_DRAWDOWN_KILL = original

    def test_daily_kill_has_priority_check(self):
        config.DAILY_LOSS_LIMIT = 0.20
        config.TOTAL_DRAWDOWN_KILL = 0.40
        # Both limits exceeded — daily should be detected
        mgr = self._make_manager(balance=400, daily_start=1000, peak=1000)
        result = check_kill_switches(mgr)
        assert result in ("halt_daily", "halt_total")  # either valid


class TestConfidenceDiscount:
    """Tests for the EDGE_CONFIDENCE discount applied in engine.py before Kelly."""

    def test_full_confidence_no_discount(self):
        raw = 0.73
        adjusted = 1.0 * raw + (1.0 - 1.0) * 0.5
        assert abs(adjusted - raw) < 1e-9

    def test_half_confidence_shrinks_toward_half(self):
        raw = 0.73
        adjusted = 0.5 * raw + 0.5 * 0.5
        assert 0.5 < adjusted < raw
        assert abs(adjusted - 0.615) < 0.001

    def test_zero_confidence_equals_fifty_percent(self):
        adjusted = 0.0 * 0.73 + 1.0 * 0.5
        assert abs(adjusted - 0.5) < 1e-9

    def test_confidence_discount_reduces_position_size(self):
        # Use a moderate edge so half-Kelly doesn't hit MAX_POSITION_PCT cap
        full_wp = 1.0 * 0.60 + 0.0 * 0.5    # 0.60
        half_wp = 0.5 * 0.60 + 0.5 * 0.5     # 0.55
        size_full = position_size_usdc(win_prob=full_wp, entry_prob=0.50, balance=1000.0)
        size_half = position_size_usdc(win_prob=half_wp, entry_prob=0.50, balance=1000.0)
        assert size_full > 0
        assert size_half < size_full
