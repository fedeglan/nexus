"""
Paper trading simulator.

Models realistic latency-arbitrage execution:
  1. Enter at Polymarket mid + slippage (simulated fill)
  2. Hold while Polymarket adjusts to reflect the Binance move
  3. Exit at the new Polymarket mid after a minimum hold period
  4. PnL = (exit_mid / entry_mid - 1) × size_usdc

This mirrors what happens in live trading: you buy underpriced
contracts and sell them once the market catches up — you do NOT
hold to settlement.
"""
import logging
import random
import threading
import time
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional

from bot.types import Trade

logger = logging.getLogger(__name__)

# Minimum seconds to hold before exiting.
# Models the time it takes for Polymarket to adjust after a Binance move.
# In practice, CLOB market makers re-quote within 30-120s.
_MIN_HOLD_S = 60

# Maximum seconds to hold. If Polymarket hasn't adjusted by this time,
# exit anyway to free capital.  Prevents capital lock-up.
_MAX_HOLD_S = 600


class PendingTrade:
    def __init__(
        self,
        trade_id: int,
        symbol: str,
        direction: str,        # UP or DOWN — which side we bought
        size_usdc: float,
        entry_prob: float,     # Polymarket mid at entry (after slippage)
        win_prob: float,       # estimated win probability (for logging)
        entry_price: float,    # Binance price at entry (for logging)
        market_id: str = "",
        contract_name: str = "",
        strategy: str = "latency_arb",
    ):
        self.trade_id = trade_id
        self.symbol = symbol
        self.direction = direction
        self.size_usdc = size_usdc
        self.entry_prob = entry_prob
        self.win_prob = win_prob
        self.entry_price = entry_price
        self.entered_at = time.time()
        self.market_id = market_id
        self.contract_name = contract_name
        self.strategy = strategy


class PaperTrader:
    """
    Manages simulated open positions. The engine calls:
        - enter_trade(...)  when an opportunity is found
        - resolve_pending(current_mids, record_trade_fn) on each tick
    """

    def __init__(self, slippage_pct: float = 0.007):
        self._slippage = slippage_pct
        self._pending: List[PendingTrade] = []
        self._lock = threading.Lock()

    def enter_trade(
        self,
        trade_id: int,
        symbol: str,
        direction: str,
        size_usdc: float,
        market_mid: float,
        win_prob: float,
        current_price: float,
        market_id: str = "",
        contract_name: str = "",
        strategy: str = "latency_arb",
    ) -> PendingTrade:
        """
        Simulate order fill with slippage. The entry_prob is slightly worse
        than the market_mid (we pay the spread + slippage).
        """
        slippage = random.uniform(0, self._slippage)
        # Buying any side → price is slightly above mid (we cross the spread)
        entry_prob = min(market_mid + slippage, 0.99)

        trade = PendingTrade(
            trade_id=trade_id,
            symbol=symbol,
            direction=direction,
            size_usdc=size_usdc,
            entry_prob=entry_prob,
            win_prob=win_prob,
            entry_price=current_price,
            market_id=market_id,
            contract_name=contract_name,
            strategy=strategy,
        )
        with self._lock:
            self._pending.append(trade)
        logger.info(
            "Paper trade entered: %s %s size=%.2f entry_prob=%.3f (mid=%.3f, slip=%.4f)",
            symbol, direction, size_usdc, entry_prob, market_mid, slippage,
        )
        return trade

    def resolve_pending(
        self,
        record_trade_fn,
    ):
        """
        Check all pending trades; exit those past the minimum hold time.

        Exit prices are fetched fresh from the Polymarket CLOB /book for each
        trade — no shared cache with entry pricing — returning the actual bid
        price (what you receive when crossing the spread to sell).

        Args:
            record_trade_fn: bot_state.record_trade callback.
        """
        from bot.pricing import get_exit_mid

        now = time.time()
        still_open = []

        with self._lock:
            snapshot = list(self._pending)

        for trade in snapshot:
            hold_s = now - trade.entered_at

            if hold_s < _MIN_HOLD_S:
                still_open.append(trade)
                continue

            # Force exit at max hold even if CLOB is unavailable
            if hold_s >= _MAX_HOLD_S:
                logger.info(
                    "[%s] Max hold time reached (%ds), force exiting", trade.symbol, int(hold_s)
                )

            # Fetch fresh CLOB bid price — bypasses all caches
            exit_mid = get_exit_mid(trade.symbol, trade.direction)

            # None means no price data available at all — hold longer if possible
            if exit_mid is None:
                if hold_s < _MAX_HOLD_S:
                    still_open.append(trade)
                    continue
                # Max hold reached with no data — exit flat (entry prob as exit)
                exit_mid = trade.entry_prob
                logger.warning("[%s] Max hold with no exit data — exiting flat", trade.symbol)

            # PnL: we bought shares at entry_prob, selling at exit_mid
            # Apply exit slippage — selling also crosses the spread.
            # Mirror entry logic: random adverse slippage up to self._slippage.
            exit_slippage = random.uniform(0, self._slippage)
            slipped_exit = max(0.01, exit_mid - exit_slippage)

            # shares = size_usdc / entry_prob
            # revenue = shares × slipped_exit
            # pnl = revenue - cost
            pnl = trade.size_usdc * (slipped_exit / trade.entry_prob - 1.0)
            win = pnl > 0

            record = Trade(
                id=trade.trade_id,
                timestamp=datetime.now(timezone.utc).isoformat(),
                symbol=trade.symbol,
                direction=trade.direction,
                size_usdc=round(trade.size_usdc, 4),
                entry_prob=round(trade.entry_prob, 4),
                exit_prob=round(slipped_exit, 4),
                pnl=round(pnl, 4),
                win=win,
                resolved=True,
                market_id=trade.market_id,
                contract_name=trade.contract_name,
                strategy=trade.strategy,
            )
            record_trade_fn(record)
            logger.info(
                "Paper trade resolved: %s %s %s pnl=%.4f (entry=%.3f exit=%.3f slip=%.4f held=%ds)",
                trade.symbol, trade.direction, "WIN" if win else "LOSS",
                pnl, trade.entry_prob, slipped_exit, exit_slippage, int(hold_s),
            )

        with self._lock:
            self._pending = still_open

    @property
    def open_count(self) -> int:
        with self._lock:
            return len(self._pending)

    def has_open_trade(self, symbol: str, direction: str) -> bool:
        with self._lock:
            return any(t.symbol == symbol and t.direction == direction for t in self._pending)
