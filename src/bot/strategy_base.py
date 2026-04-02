"""
Base class for trading strategies.

Each strategy implements `evaluate(ctx)` which receives a shared context dict
from the engine and can place trades via the paper/live trader.
"""
from abc import ABC, abstractmethod


class Strategy(ABC):
    """Minimal interface for a pluggable trading strategy."""

    name: str

    @abstractmethod
    def is_enabled(self) -> bool:
        """Return True if this strategy should run on this engine cycle."""
        ...

    @abstractmethod
    async def evaluate(self, ctx: dict) -> None:
        """
        Evaluate the current market state and optionally place trades.

        ctx keys:
            current_prices: Dict[str, float]   — latest Binance prices
            price_changes:  Dict[str, float]   — 30s rolling changes
            paper_trader:   PaperTrader
            live_trader:    LiveTrader
            client:         PolymarketClient
            state:          BotState snapshot
            last_trade_time: Dict[str, float]  — per-symbol throttle tracker
            engine:         ArbitrageEngine ref
        """
        ...
