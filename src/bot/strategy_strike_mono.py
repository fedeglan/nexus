"""
Strike monotonicity arbitrage strategy.

Detects violations of the no-arbitrage condition across Polymarket strike-level
markets:  P(above K_low) >= P(above K_high)  when K_low < K_high.

When this condition is violated, the strategy:
  1. BUYs YES on the underpriced (lower strike) market
  2. BUYs NO on the overpriced (higher strike) market
     (buying NO is economically equivalent to shorting YES)

Both legs are BUY orders — no naked shorting required.

The profit is locked in when the violation converges back to monotonic ordering,
or at settlement if both markets resolve correctly.
"""
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import config
from bot.strategy_base import Strategy
from bot.state import bot_state
from bot.types import StrikeArbLogEntry
from bot.market_discovery import MarketInfo, get_cached_markets

logger = logging.getLogger(__name__)

# Regex to parse strike price from Polymarket question text.
# Handles: "above $65,000", "below $2,500", "hit $100,000.50", "dip to $60,000"
_STRIKE_RE = re.compile(
    r'(?:above|below|hit|reach|dip\s+to)\s+\$?([\d,]+(?:\.\d+)?)',
    re.IGNORECASE,
)


@dataclass
class ParsedMarket:
    """A MarketInfo enriched with parsed strike and expiry."""
    market: MarketInfo
    strike: float
    expiry: str  # YYYY-MM-DD


@dataclass
class StrikeViolation:
    """A detected monotonicity violation between two strike-level markets."""
    symbol: str
    expiry: str
    low: ParsedMarket       # lower strike — should have HIGHER up_mid
    high: ParsedMarket      # higher strike — should have LOWER up_mid
    violation_edge: float   # high.up_mid - low.up_mid (positive = violation)


# ── Parsing helpers ──────────────────────────────────────────────────────────


def parse_strike(question: str) -> Optional[float]:
    """
    Extract a dollar strike price from a Polymarket question.

    Examples:
        "Will Bitcoin be above $65,000 on April 1?"  → 65000.0
        "Will Ethereum dip to $2,500?"               → 2500.0
        "Will BTC hit $100,000.50?"                  → 100000.5
        "What color is the sky?"                     → None
    """
    m = _STRIKE_RE.search(question)
    if m is None:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except (ValueError, TypeError):
        return None


def _parse_expiry(end_date: str) -> str:
    """Normalize end_date ISO string to YYYY-MM-DD."""
    if not end_date:
        return ""
    return end_date[:10]


# ── Violation detection ──────────────────────────────────────────────────────


def scan_violations(symbol: str) -> List[StrikeViolation]:
    """
    Scan all active markets for a symbol and detect monotonicity violations.

    Returns violations sorted by edge descending (best opportunity first).
    """
    markets = get_cached_markets(symbol)
    if not markets:
        return []

    # Parse strike and expiry from each market
    parsed: List[ParsedMarket] = []
    for m in markets:
        strike = parse_strike(m.question)
        if strike is None:
            continue
        expiry = _parse_expiry(m.end_date)
        if not expiry:
            continue
        parsed.append(ParsedMarket(market=m, strike=strike, expiry=expiry))

    if len(parsed) < 2:
        return []

    # Group by expiry
    by_expiry: Dict[str, List[ParsedMarket]] = defaultdict(list)
    for pm in parsed:
        by_expiry[pm.expiry].append(pm)

    violations: List[StrikeViolation] = []

    for expiry, group in by_expiry.items():
        if len(group) < 2:
            continue

        # Sort by strike ascending
        group.sort(key=lambda pm: pm.strike)

        # Walk adjacent pairs: low strike should have >= up_mid than high strike
        for i in range(len(group) - 1):
            low = group[i]
            high = group[i + 1]

            # Check monotonicity: P(above low_strike) should be >= P(above high_strike)
            # A violation means high.up_mid > low.up_mid
            edge = high.market.up_mid - low.market.up_mid
            if edge <= 0:
                continue  # No violation — monotonic

            # Check strike distance
            strike_dist = high.strike - low.strike
            if strike_dist > config.SM_MAX_SPREAD_WIDTH:
                continue

            violations.append(StrikeViolation(
                symbol=symbol,
                expiry=expiry,
                low=low,
                high=high,
                violation_edge=edge,
            ))

    # Sort by edge descending — trade the largest violations first
    violations.sort(key=lambda v: v.violation_edge, reverse=True)

    if violations:
        logger.info(
            "[%s] Found %d monotonicity violation(s). Best: $%.0f/$%.0f edge=%.3f",
            symbol, len(violations),
            violations[0].low.strike, violations[0].high.strike,
            violations[0].violation_edge,
        )

    return violations


# ── Strategy class ───────────────────────────────────────────────────────────


class StrikeMonoStrategy(Strategy):
    """Strike monotonicity arbitrage — exploits mispriced strike spreads."""

    name = "strike_mono"

    def __init__(self):
        self._last_scan_time: float = 0.0
        # Track active spread IDs to avoid duplicate entries
        self._active_spreads: Dict[str, float] = {}  # spread_key → entered_at

    def is_enabled(self) -> bool:
        return config.STRIKE_MONO_ENABLED

    async def evaluate(self, ctx: dict) -> None:
        now = time.time()

        # Throttle scanning
        if now - self._last_scan_time < config.SM_SCAN_INTERVAL_S:
            return

        self._last_scan_time = now
        state = ctx["state"]

        for symbol in ["BTC", "ETH"]:
            violations = scan_violations(symbol)

            for v in violations:
                spread_key = f"{v.symbol}:{v.expiry}:{v.low.strike:.0f}/{v.high.strike:.0f}"

                # Skip if we already have this spread open
                if spread_key in self._active_spreads:
                    continue

                # Check minimum edge
                if v.violation_edge < config.SM_MIN_VIOLATION_EDGE:
                    # Log the skip
                    self._push_log(v, "SKIP",
                                   f"edge {v.violation_edge:.3f} < {config.SM_MIN_VIOLATION_EDGE:.3f}")
                    continue

                # Position sizing: proportional to edge, capped
                frac = min(v.violation_edge * 2.0, config.SM_MAX_POSITION_PCT)
                size_usdc = frac * state.balance

                if size_usdc < 1.0:
                    self._push_log(v, "SKIP", f"size ${size_usdc:.2f} < $1 min")
                    continue

                # Execute the spread trade
                self._push_log(v, "TRADE", "", size_usdc)

                trade_id_low = bot_state.next_trade_id()
                trade_id_high = bot_state.next_trade_id()

                # Determine active trader
                trader = ctx["paper_trader"] if config.PAPER_MODE else ctx["live_trader"]

                # Leg 1: BUY YES on underpriced lower strike
                low_name = f"SPREAD {v.low.strike:.0f}/{v.high.strike:.0f} — BUY YES {v.low.strike:.0f}"
                if config.PAPER_MODE:
                    trader.enter_trade(
                        trade_id=trade_id_low,
                        symbol=symbol,
                        direction="UP",
                        size_usdc=size_usdc / 2,
                        market_mid=v.low.market.up_mid,
                        win_prob=0.5,  # spread trade — not directional
                        current_price=ctx["current_prices"].get(symbol, 0.0),
                        market_id=v.low.market.market_id,
                        contract_name=low_name,
                        strategy="strike_mono",
                    )
                else:
                    trader.enter_trade(
                        trade_id=trade_id_low,
                        symbol=symbol,
                        direction="UP",
                        size_usdc=size_usdc / 2,
                        market_mid=v.low.market.up_mid,
                        win_prob=0.5,
                        token_id=v.low.market.up_token_id,
                        market_id=v.low.market.market_id,
                        contract_name=low_name,
                        strategy="strike_mono",
                    )

                # Leg 2: BUY NO on overpriced higher strike (= economic short YES)
                high_name = f"SPREAD {v.low.strike:.0f}/{v.high.strike:.0f} — BUY NO {v.high.strike:.0f}"
                if config.PAPER_MODE:
                    trader.enter_trade(
                        trade_id=trade_id_high,
                        symbol=symbol,
                        direction="DOWN",
                        size_usdc=size_usdc / 2,
                        market_mid=v.high.market.down_mid,
                        win_prob=0.5,
                        current_price=ctx["current_prices"].get(symbol, 0.0),
                        market_id=v.high.market.market_id,
                        contract_name=high_name,
                        strategy="strike_mono",
                    )
                else:
                    trader.enter_trade(
                        trade_id=trade_id_high,
                        symbol=symbol,
                        direction="DOWN",
                        size_usdc=size_usdc / 2,
                        market_mid=v.high.market.down_mid,
                        win_prob=0.5,
                        token_id=v.high.market.down_token_id,
                        market_id=v.high.market.market_id,
                        contract_name=high_name,
                        strategy="strike_mono",
                    )

                self._active_spreads[spread_key] = now
                ctx["last_trade_time"][symbol] = now

                logger.info(
                    "Strike spread entered: %s %s edge=%.3f size=$%.2f",
                    symbol, spread_key, v.violation_edge, size_usdc,
                )

        # Clean up stale spread tracking (older than 15 minutes)
        stale = [k for k, t in self._active_spreads.items() if now - t > 900]
        for k in stale:
            del self._active_spreads[k]

    def _push_log(self, v: StrikeViolation, decision: str, reason: str,
                  size_usdc: float = 0.0):
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        bot_state.push_quant_log(StrikeArbLogEntry(
            timestamp=ts,
            symbol=v.symbol,
            strategy="strike_mono",
            expiry=v.expiry,
            low_strike=v.low.strike,
            high_strike=v.high.strike,
            low_prob=round(v.low.market.up_mid, 4),
            high_prob=round(v.high.market.up_mid, 4),
            violation_edge=round(v.violation_edge, 4),
            decision=decision,
            reason=reason,
            size_usdc=round(size_usdc, 2),
        ))
