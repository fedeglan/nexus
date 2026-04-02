"""
Latency arbitrage strategy — extracted from ArbitrageEngine._check_and_trade().

Detects when Binance price moves create a divergence from Polymarket odds,
and trades the underpriced side before market makers reprice.
"""
import logging
import time
from datetime import datetime, timezone

import config
from bot.strategy_base import Strategy
from bot.state import bot_state
from bot.types import QuantLogEntry
from bot.arbitrage import find_best_opportunity, implied_probability, calculate_edge
from bot.risk_manager import (
    position_size_usdc, kelly_fraction, win_payout_from_prob,
)
from bot.market_discovery import get_best_market
from bot.pricing import check_entry_liquidity, get_midpoints

logger = logging.getLogger(__name__)

# Backoff parameters for consecutive API failures
_BACKOFF_BASE_S: float = 5.0
_BACKOFF_MAX_S: float = 60.0


class LatencyArbStrategy(Strategy):
    """Latency arbitrage: exploit Binance→Polymarket price update lag."""

    name = "latency_arb"

    def __init__(self):
        self._consecutive_failures: int = 0
        self._backoff_until: float = 0.0
        self._min_trade_interval: float = 30.0

    def is_enabled(self) -> bool:
        return config.LATENCY_ARB_ENABLED

    async def evaluate(self, ctx: dict) -> None:
        current_prices = ctx["current_prices"]
        price_changes = ctx["price_changes"]
        last_trade_time = ctx["last_trade_time"]
        state = ctx["state"]

        # Backoff after consecutive API failures
        if time.time() < self._backoff_until:
            return

        # Wait for price data
        if current_prices.get("BTC", 0) == 0:
            return

        for symbol in ["BTC", "ETH"]:
            price_change = price_changes.get(symbol, 0.0)
            current_price = current_prices.get(symbol, 0.0)

            # Skip non-events
            if abs(price_change) < config.MIN_PRICE_CHANGE_PCT:
                continue

            # Get market and midpoints
            best_market = get_best_market(symbol)
            if best_market is None:
                continue

            mids = get_midpoints(symbol)
            up_mid = mids["UP"]
            down_mid = mids["DOWN"]

            # Calculate full edge for both directions (always, for quant log)
            imp_up = implied_probability(price_change, "UP")
            imp_down = implied_probability(price_change, "DOWN")
            edge_up = calculate_edge(price_change, up_mid, "UP")
            edge_down = calculate_edge(price_change, down_mid, "DOWN")

            # Determine decision + reason
            decision = "SKIP"
            reason = ""
            direction = ""
            size = 0.0
            k_frac = 0.0
            hk_frac = 0.0

            # Determine active trader
            trader = ctx["paper_trader"] if config.PAPER_MODE else ctx["live_trader"]

            # Check blockers in order
            last_trade = last_trade_time.get(symbol, 0)
            throttled = time.time() - last_trade < self._min_trade_interval
            has_open = trader.has_open_trade(symbol, "UP") or trader.has_open_trade(symbol, "DOWN")

            if throttled:
                reason = "throttle"
            elif has_open:
                reason = "open position"
            else:
                result = find_best_opportunity(
                    price_change_pct=price_change,
                    up_mid=up_mid,
                    down_mid=down_mid,
                    edge_threshold=config.EDGE_THRESHOLD,
                )
                if result is None:
                    reason = f"below {config.EDGE_THRESHOLD*100:.1f}% threshold"
                else:
                    direction, edge = result
                    entry_prob = up_mid if direction == "UP" else down_mid
                    # Confidence discount: blend sigmoid output toward 0.50
                    raw_prob = entry_prob + edge
                    win_prob = config.EDGE_CONFIDENCE * raw_prob + (1.0 - config.EDGE_CONFIDENCE) * 0.5

                    payout = win_payout_from_prob(entry_prob)
                    k_frac = kelly_fraction(win_prob, payout)
                    hk_frac = k_frac * 0.5

                    size = position_size_usdc(
                        win_prob=win_prob,
                        entry_prob=entry_prob,
                        balance=state.balance,
                    )

                    if size < 1.0:
                        reason = f"size ${size:.2f} < $1 min"
                    else:
                        liq = check_entry_liquidity(symbol, direction, size)
                        if not liq["ok"]:
                            reason = f"illiquid ({liq['reason']})"
                        else:
                            decision = "TRADE"

            # Push quant log entry
            ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
            bot_state.push_quant_log(QuantLogEntry(
                timestamp=ts, symbol=symbol,
                price_change_pct=round(price_change, 4),
                up_mid=round(up_mid, 4), down_mid=round(down_mid, 4),
                implied_up=round(imp_up, 4), implied_down=round(imp_down, 4),
                edge_up=round(edge_up, 4), edge_down=round(edge_down, 4),
                decision=decision, reason=reason,
                direction=direction, size_usdc=round(size, 2),
                kelly_frac=round(k_frac, 4), half_kelly=round(hk_frac, 4),
                strategy="latency_arb",
            ))

            if decision != "TRADE":
                continue

            # ── Execute trade ───────────────────────────────────────────
            trade_id = bot_state.next_trade_id()
            mkt_id = best_market.market_id
            mkt_name = best_market.question
            token_id = best_market.up_token_id if direction == "UP" else best_market.down_token_id

            if config.PAPER_MODE:
                ctx["paper_trader"].enter_trade(
                    trade_id=trade_id,
                    symbol=symbol,
                    direction=direction,
                    size_usdc=size,
                    market_mid=entry_prob,
                    win_prob=win_prob,
                    current_price=current_price,
                    market_id=mkt_id,
                    contract_name=mkt_name,
                    strategy="latency_arb",
                )
            else:
                position = ctx["live_trader"].enter_trade(
                    trade_id=trade_id,
                    symbol=symbol,
                    direction=direction,
                    size_usdc=size,
                    market_mid=entry_prob,
                    win_prob=win_prob,
                    token_id=token_id,
                    market_id=mkt_id,
                    contract_name=mkt_name,
                    strategy="latency_arb",
                )
                if position is None:
                    self._consecutive_failures += 1
                    delay = min(_BACKOFF_BASE_S * (2 ** (self._consecutive_failures - 1)), _BACKOFF_MAX_S)
                    self._backoff_until = time.time() + delay
                    logger.warning("[%s] Trade placement failed — backing off %ds (attempt %d)",
                                   symbol, delay, self._consecutive_failures)
                    continue

            self._consecutive_failures = 0
            last_trade_time[symbol] = time.time()
            logger.info(
                "Trade placed: %s %s size=%.2f edge=%.3f win_prob=%.3f kelly=%.3f market='%s'",
                symbol, direction, size, edge, win_prob, hk_frac, mkt_name[:50],
            )
