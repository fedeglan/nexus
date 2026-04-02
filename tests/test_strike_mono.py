"""Tests for strike monotonicity arbitrage strategy."""
import pytest

from bot.strategy_strike_mono import parse_strike, scan_violations, ParsedMarket
from bot.market_discovery import MarketInfo


# ── Strike parsing tests ─────────────────────────────────────────────────────


def test_parse_strike_above():
    assert parse_strike("Will Bitcoin be above $65,000 on April 1?") == 65000.0


def test_parse_strike_above_no_comma():
    assert parse_strike("Will BTC be above $100000?") == 100000.0


def test_parse_strike_dip():
    assert parse_strike("Will Bitcoin dip to $60,000?") == 60000.0


def test_parse_strike_below():
    assert parse_strike("Will ETH be below $2,500 on April 5?") == 2500.0


def test_parse_strike_hit():
    assert parse_strike("Will BTC hit $75,000 before Friday?") == 75000.0


def test_parse_strike_reach():
    assert parse_strike("Will Ethereum reach $4,000 this week?") == 4000.0


def test_parse_strike_decimals():
    assert parse_strike("Will BTC be above $65,432.50?") == 65432.5


def test_parse_strike_no_match():
    assert parse_strike("What color is the sky?") is None


def test_parse_strike_no_dollar_keyword():
    """Must have a direction keyword (above/below/hit/reach/dip)."""
    assert parse_strike("Bitcoin $65,000 prediction market") is None


# ── Violation detection tests ────────────────────────────────────────────────


def _make_market(question: str, up_mid: float, end_date: str = "2026-04-10T23:59:00Z",
                 market_id: str = "m1", volume_24h: float = 10000.0) -> MarketInfo:
    return MarketInfo(
        market_id=market_id,
        question=question,
        symbol="BTC",
        up_token_id=f"tok-up-{market_id}",
        down_token_id=f"tok-dn-{market_id}",
        up_mid=up_mid,
        down_mid=1.0 - up_mid,
        volume=50000.0,
        volume_24h=volume_24h,
        end_date=end_date,
    )


def test_detect_violation(monkeypatch):
    """P(>65k)=0.60, P(>70k)=0.65 is a violation (high strike should be lower prob)."""
    markets = [
        _make_market("Will Bitcoin be above $65,000 on April 10?", 0.60, market_id="m1"),
        _make_market("Will Bitcoin be above $70,000 on April 10?", 0.65, market_id="m2"),
    ]
    monkeypatch.setattr("bot.strategy_strike_mono.get_cached_markets", lambda s: markets)

    violations = scan_violations("BTC")
    assert len(violations) == 1
    v = violations[0]
    assert v.low.strike == 65000.0
    assert v.high.strike == 70000.0
    assert abs(v.violation_edge - 0.05) < 1e-9


def test_no_violation_monotonic(monkeypatch):
    """P(>65k)=0.70, P(>70k)=0.60 is correctly monotonic — no violation."""
    markets = [
        _make_market("Will Bitcoin be above $65,000 on April 10?", 0.70, market_id="m1"),
        _make_market("Will Bitcoin be above $70,000 on April 10?", 0.60, market_id="m2"),
    ]
    monkeypatch.setattr("bot.strategy_strike_mono.get_cached_markets", lambda s: markets)

    violations = scan_violations("BTC")
    assert len(violations) == 0


def test_violation_below_threshold(monkeypatch):
    """Violation of 0.02 with min_edge=0.03 should be detected but filtered by strategy."""
    import config
    markets = [
        _make_market("Will Bitcoin be above $65,000 on April 10?", 0.60, market_id="m1"),
        _make_market("Will Bitcoin be above $70,000 on April 10?", 0.62, market_id="m2"),
    ]
    monkeypatch.setattr("bot.strategy_strike_mono.get_cached_markets", lambda s: markets)

    # scan_violations returns all violations (filtering by SM_MIN_VIOLATION_EDGE
    # is done by the strategy's evaluate(), not by scan_violations itself)
    violations = scan_violations("BTC")
    assert len(violations) == 1
    assert abs(violations[0].violation_edge - 0.02) < 1e-9


def test_multiple_expiries_grouped_separately(monkeypatch):
    """Markets with different expiries should not be compared against each other."""
    markets = [
        _make_market("Will Bitcoin be above $65,000 on April 10?", 0.60,
                     end_date="2026-04-10T23:59:00Z", market_id="m1"),
        _make_market("Will Bitcoin be above $70,000 on April 15?", 0.65,
                     end_date="2026-04-15T23:59:00Z", market_id="m2"),
    ]
    monkeypatch.setattr("bot.strategy_strike_mono.get_cached_markets", lambda s: markets)

    # Different expiries → no same-group comparison → no violation
    violations = scan_violations("BTC")
    assert len(violations) == 0


def test_three_strikes_one_violation(monkeypatch):
    """With 3 strikes, only the adjacent pair that violates should be detected."""
    markets = [
        _make_market("Will Bitcoin be above $60,000 on April 10?", 0.80, market_id="m1"),
        _make_market("Will Bitcoin be above $65,000 on April 10?", 0.55, market_id="m2"),  # ← proper
        _make_market("Will Bitcoin be above $70,000 on April 10?", 0.60, market_id="m3"),  # ← violation vs 65k
    ]
    monkeypatch.setattr("bot.strategy_strike_mono.get_cached_markets", lambda s: markets)

    violations = scan_violations("BTC")
    assert len(violations) == 1
    assert violations[0].low.strike == 65000.0
    assert violations[0].high.strike == 70000.0
    assert abs(violations[0].violation_edge - 0.05) < 1e-9


def test_no_markets_returns_empty(monkeypatch):
    monkeypatch.setattr("bot.strategy_strike_mono.get_cached_markets", lambda s: [])
    assert scan_violations("BTC") == []


def test_unparseable_questions_skipped(monkeypatch):
    """Markets without parseable strike should be skipped gracefully."""
    markets = [
        _make_market("What will happen with Bitcoin next week?", 0.60, market_id="m1"),
        _make_market("Will Bitcoin be above $70,000 on April 10?", 0.65, market_id="m2"),
    ]
    monkeypatch.setattr("bot.strategy_strike_mono.get_cached_markets", lambda s: markets)

    # Only one parseable market → not enough for a pair → no violations
    violations = scan_violations("BTC")
    assert len(violations) == 0
