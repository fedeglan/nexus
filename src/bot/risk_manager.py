"""
Risk management: Kelly Criterion sizing, position limits, and kill switches.
"""
from typing import Optional
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config


def kelly_fraction(win_prob: float, win_payout: float = 1.0) -> float:
    """
    Full Kelly Criterion.

    f* = (b * p - q) / b
    where:
        b = net odds (payout per unit risked, i.e. win_payout)
        p = probability of winning
        q = 1 - p

    Returns fraction of bankroll to bet, clamped to [0, KELLY_CAP].
    """
    if win_prob <= 0 or win_prob >= 1:
        return 0.0
    b = win_payout
    p = win_prob
    q = 1.0 - p
    f = (b * p - q) / b
    return max(0.0, min(f, config.KELLY_CAP))


def win_payout_from_prob(entry_prob: float) -> float:
    """
    Given the entry price on a binary market (= probability), compute the net payout.
    If we buy at 0.72, we pay 0.72 and receive 1.00 on win → net payout = (1 - 0.72) / 0.72
    """
    if entry_prob <= 0 or entry_prob >= 1:
        return 0.0
    return (1.0 - entry_prob) / entry_prob


def position_size_usdc(
    win_prob: float,
    entry_prob: float,
    balance: float,
) -> float:
    """
    Compute position size in USDC using Kelly, capped at MAX_POSITION_PCT.

    Args:
        win_prob: estimated probability of winning (from arbitrage edge)
        entry_prob: Polymarket midpoint (the price we pay)
        balance: current portfolio balance

    Returns:
        USDC amount to bet
    """
    payout = win_payout_from_prob(entry_prob)
    frac = kelly_fraction(win_prob, payout)
    # Half Kelly for additional safety
    frac = frac * 0.5
    max_size = balance * config.MAX_POSITION_PCT
    return min(frac * balance, max_size)


def check_kill_switches(state) -> Optional[str]:
    """
    Check if any kill switch should halt trading.

    Returns:
        'halt_daily'  — daily loss limit exceeded
        'halt_total'  — total drawdown kill switch triggered
        None          — trading can continue
    """
    s = state.get()
    if s.daily_pnl_pct <= -config.DAILY_LOSS_LIMIT:
        return "halt_daily"
    if s.drawdown >= config.TOTAL_DRAWDOWN_KILL:
        return "halt_total"
    return None


def halt_reason_message(reason: str) -> str:
    messages = {
        "halt_daily": f"Daily loss limit reached ({config.DAILY_LOSS_LIMIT*100:.0f}%). Bot halted until UTC midnight.",
        "halt_total": f"Total drawdown kill switch triggered ({config.TOTAL_DRAWDOWN_KILL*100:.0f}%). Manual restart required.",
    }
    return messages.get(reason, "Unknown halt reason.")
