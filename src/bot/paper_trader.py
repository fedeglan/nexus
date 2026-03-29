"""
Paper trading simulator.
Executes simulated trades with realistic slippage and resolves them
based on subsequent Binance price movements.
"""
import asyncio
import logging
import random
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


class PendingTrade:
    def __init__(
        self,
        trade_id: int,
        symbol: str,
        direction: str,
        size_usdc: float,
        entry_prob: float,
        win_prob: float,
        entry_price: float,      # Binance price at entry
        resolve_at: float,       # unix timestamp when to resolve
        contract_minutes: int,   # 5 or 15
    ):
        self.trade_id = trade_id
        self.symbol = symbol
        self.direction = direction
        self.size_usdc = size_usdc
        self.entry_prob = entry_prob
        self.win_prob = win_prob
        self.entry_price = entry_price
        self.resolve_at = resolve_at
        self.contract_minutes = contract_minutes


class PaperTrader:
    """
    Manages simulated open positions. The engine calls:
        - `enter_trade(...)` when an opportunity is found
        - `resolve_pending(current_prices, record_trade_fn)` on each tick to settle due trades
    """

    def __init__(self, slippage_pct: float = 0.007):
        self._slippage = slippage_pct
        self._pending: List[PendingTrade] = []

    def enter_trade(
        self,
        trade_id: int,
        symbol: str,
        direction: str,
        size_usdc: float,
        market_mid: float,
        win_prob: float,
        current_price: float,
        contract_minutes: int = 15,
    ) -> PendingTrade:
        """
        Simulate order fill with slippage. The entry_prob is slightly worse
        than the market_mid (we pay the spread + slippage).
        """
        slippage = random.uniform(0, self._slippage)
        if direction == "UP":
            # Buying the "UP" side → price is slightly above mid
            entry_prob = min(market_mid + slippage, 0.99)
        else:
            # Buying the "DOWN" side
            entry_prob = min(market_mid + slippage, 0.99)

        resolve_at = time.time() + contract_minutes * 60
        trade = PendingTrade(
            trade_id=trade_id,
            symbol=symbol,
            direction=direction,
            size_usdc=size_usdc,
            entry_prob=entry_prob,
            win_prob=win_prob,
            entry_price=current_price,
            resolve_at=resolve_at,
            contract_minutes=contract_minutes,
        )
        self._pending.append(trade)
        logger.info(
            "Paper trade entered: %s %s size=%.2f entry_prob=%.3f",
            symbol, direction, size_usdc, entry_prob,
        )
        return trade

    def resolve_pending(
        self,
        current_prices: Dict[str, float],
        record_trade_fn,
    ):
        """
        Check all pending trades; resolve any that are due.
        Uses the actual Binance price change to determine win/loss.
        """
        now = time.time()
        still_open = []

        for trade in self._pending:
            if now < trade.resolve_at:
                still_open.append(trade)
                continue

            current_price = current_prices.get(trade.symbol, trade.entry_price)
            win = self._determine_outcome(trade, current_price)

            if win:
                # Profit = size × (1/entry_prob - 1)  (payout in USDC)
                pnl = trade.size_usdc * (1.0 / trade.entry_prob - 1.0)
                exit_prob = 1.0
            else:
                pnl = -trade.size_usdc
                exit_prob = 0.0

            from bot.state import Trade as TradeRecord
            record = TradeRecord(
                id=trade.trade_id,
                timestamp=datetime.now(timezone.utc).isoformat(),
                symbol=trade.symbol,
                direction=trade.direction,
                size_usdc=round(trade.size_usdc, 4),
                entry_prob=round(trade.entry_prob, 4),
                exit_prob=exit_prob,
                pnl=round(pnl, 4),
                win=win,
                resolved=True,
            )
            record_trade_fn(record)
            logger.info(
                "Paper trade resolved: %s %s %s pnl=%.4f",
                trade.symbol, trade.direction, "WIN" if win else "LOSS", pnl,
            )

        self._pending = still_open

    def _determine_outcome(self, trade: PendingTrade, current_price: float) -> bool:
        """
        Determine if the trade won based on Binance price at resolution.
        With a realistic edge, the win_prob already accounts for the arbitrage advantage.
        Add slight noise to simulate imperfect prediction.
        """
        actual_change = (current_price - trade.entry_price) / trade.entry_price * 100
        if trade.direction == "UP":
            # Win if price went up
            if actual_change > 0.05:
                return True
            elif actual_change < -0.05:
                return False
            else:
                # Ambiguous; use win probability
                return random.random() < trade.win_prob
        else:
            # DOWN — win if price went down
            if actual_change < -0.05:
                return True
            elif actual_change > 0.05:
                return False
            else:
                return random.random() < trade.win_prob

    @property
    def open_count(self) -> int:
        return len(self._pending)

    def has_open_trade(self, symbol: str, direction: str) -> bool:
        return any(t.symbol == symbol and t.direction == direction for t in self._pending)
