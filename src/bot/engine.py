"""
Arbitrage engine — main bot loop.
Runs as a background thread. Connects to Binance WebSocket, polls
Polymarket markets, detects arbitrage opportunities, and executes trades.
"""
import asyncio
import logging
import sys
import os
import threading
import time
from typing import Dict, Optional

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config
from bot.state import bot_state
from bot.binance_feed import BinanceFeed
from bot.arbitrage import find_best_opportunity
from bot.risk_manager import check_kill_switches, position_size_usdc, halt_reason_message
from bot.paper_trader import PaperTrader
from bot.polymarket_client import PolymarketClient, get_active_markets, get_midpoints

logger = logging.getLogger(__name__)


class ArbitrageEngine(threading.Thread):
    """
    Background thread that runs the bot loop.
    Safe to start/stop multiple times.
    """

    def __init__(self):
        super().__init__(daemon=True, name="ArbitrageEngine")
        self._stop_event = threading.Event()
        self._paper_trader = PaperTrader(slippage_pct=config.SLIPPAGE_PCT)
        self._client = PolymarketClient(paper_mode=config.PAPER_MODE)
        self._current_prices: Dict[str, float] = {"BTC": 0.0, "ETH": 0.0}
        self._price_changes: Dict[str, float] = {"BTC": 0.0, "ETH": 0.0}
        self._last_trade_time: Dict[str, float] = {}  # symbol → timestamp
        self._min_trade_interval = 30.0  # seconds between trades on same symbol

    def stop(self):
        self._stop_event.set()

    def run(self):
        asyncio.run(self._main_loop())

    async def _main_loop(self):
        feed = BinanceFeed(on_price_update=self._on_price_update)
        feed_task = asyncio.create_task(feed.start())

        logger.info("Arbitrage engine started in %s mode", "PAPER" if config.PAPER_MODE else "LIVE")

        while not self._stop_event.is_set():
            try:
                bot_state.reset_daily_if_needed()
                await self._check_and_trade()
                # Resolve any pending paper trades
                self._paper_trader.resolve_pending(
                    self._current_prices,
                    bot_state.record_trade,
                )
            except Exception as e:
                logger.error("Engine loop error: %s", e)
            await asyncio.sleep(config.CHECK_INTERVAL_S)

        feed.stop()
        feed_task.cancel()
        bot_state.set_status("stopped")
        logger.info("Arbitrage engine stopped")

    def _on_price_update(self, symbol: str, price: float, change_pct: float):
        self._current_prices[symbol] = price
        self._price_changes[symbol] = change_pct
        bot_state.update_prices(symbol, price, change_pct)

    async def _check_and_trade(self):
        state = bot_state.get()

        # Kill switch check
        halt = check_kill_switches(bot_state)
        if halt:
            msg = halt_reason_message(halt)
            logger.warning("KILL SWITCH: %s", msg)
            bot_state.set_status("halted", msg)
            self._stop_event.set()
            return

        if state.status == "halted":
            return

        # Wait for price data
        if self._current_prices["BTC"] == 0:
            return

        for symbol in ["BTC", "ETH"]:
            price_change = self._price_changes.get(symbol, 0.0)
            current_price = self._current_prices.get(symbol, 0.0)

            if abs(price_change) < 0.1:
                # Not enough movement to warrant a check
                continue

            # Throttle: don't trade same symbol too frequently
            last_trade = self._last_trade_time.get(symbol, 0)
            if time.time() - last_trade < self._min_trade_interval:
                continue

            # Skip if already have open trade on this symbol
            if self._paper_trader.has_open_trade(symbol, "UP") or \
               self._paper_trader.has_open_trade(symbol, "DOWN"):
                continue

            # Get current Polymarket midpoints (simulated or real)
            mids = get_midpoints(symbol, self._current_prices["BTC"], self._current_prices["ETH"])
            up_mid = mids["UP"]
            down_mid = mids["DOWN"]

            # Detect opportunity
            result = find_best_opportunity(
                price_change_pct=price_change,
                up_mid=up_mid,
                down_mid=down_mid,
                edge_threshold=config.EDGE_THRESHOLD,
            )

            if result is None:
                continue

            direction, edge = result
            entry_prob = up_mid if direction == "UP" else down_mid
            win_prob = entry_prob + edge  # our estimated probability

            # Size position
            size = position_size_usdc(
                win_prob=win_prob,
                entry_prob=entry_prob,
                balance=state.balance,
            )

            if size < 1.0:
                continue  # too small to be worth it

            trade_id = bot_state.next_trade_id()

            if config.PAPER_MODE:
                self._paper_trader.enter_trade(
                    trade_id=trade_id,
                    symbol=symbol,
                    direction=direction,
                    size_usdc=size,
                    market_mid=entry_prob,
                    win_prob=win_prob,
                    current_price=current_price,
                    contract_minutes=15,
                )
            else:
                # Live mode: find relevant market token_id and place order
                markets = get_active_markets(min_volume=config.MIN_MARKET_LIQUIDITY)
                market = next(
                    (m for m in markets if m.symbol == symbol),
                    None,
                )
                if market is None:
                    continue
                token_id = market.token_id
                order_id = self._client.place_order(
                    token_id=token_id,
                    side=direction,
                    size_usdc=size,
                    price=entry_prob,
                )
                if order_id is None:
                    continue

            self._last_trade_time[symbol] = time.time()
            logger.info(
                "Trade placed: %s %s size=%.2f edge=%.3f win_prob=%.3f",
                symbol, direction, size, edge, win_prob,
            )


# Singleton engine
_engine: Optional[ArbitrageEngine] = None
_engine_lock = threading.Lock()


def start_bot(paper_mode: bool = True):
    global _engine
    with _engine_lock:
        if _engine is not None and _engine.is_alive():
            logger.warning("Engine already running")
            return

        config.PAPER_MODE = paper_mode
        status = "paper" if paper_mode else "live"
        bot_state.set_status(status)

        _engine = ArbitrageEngine()
        _engine.start()
        logger.info("Bot started (%s mode)", status)


def stop_bot():
    global _engine
    with _engine_lock:
        if _engine is None or not _engine.is_alive():
            bot_state.set_status("stopped")
            return
        _engine.stop()
        _engine = None
    bot_state.set_status("stopped")
    logger.info("Bot stopped")


def is_running() -> bool:
    global _engine
    with _engine_lock:
        return _engine is not None and _engine.is_alive()
