"""
Arbitrage engine — main bot loop.
Runs as a background thread. Connects to Binance WebSocket,
dispatches registered strategies, and manages position lifecycle.
"""
import asyncio
import logging
import threading
import time
from typing import Dict, Optional

import config
from bot.state import bot_state
from bot.binance_feed import BinanceFeed
from bot.risk_manager import check_kill_switches, halt_reason_message
from bot.paper_trader import PaperTrader
from bot.live_trader import LiveTrader
from bot.order_client import PolymarketClient

logger = logging.getLogger(__name__)

# Live balance sync interval
_BALANCE_SYNC_INTERVAL_S: float = 30.0


class ArbitrageEngine(threading.Thread):
    """
    Background thread that runs the bot loop.
    Safe to start/stop multiple times.
    """

    def __init__(self):
        super().__init__(daemon=True, name="ArbitrageEngine")
        self._stop_event = threading.Event()
        self._client = PolymarketClient(paper_mode=config.PAPER_MODE)
        self._paper_trader = PaperTrader(slippage_pct=config.SLIPPAGE_PCT)
        self._live_trader  = LiveTrader(client=self._client)
        self._current_prices: Dict[str, float] = {"BTC": 0.0, "ETH": 0.0}
        self._price_changes: Dict[str, float]  = {"BTC": 0.0, "ETH": 0.0}
        self._last_trade_time: Dict[str, float] = {}
        self._last_balance_sync: float = 0.0

        # Register strategies
        from bot.strategy_latency_arb import LatencyArbStrategy
        from bot.strategy_strike_mono import StrikeMonoStrategy
        self._strategies = [LatencyArbStrategy(), StrikeMonoStrategy()]

    def stop(self):
        self._stop_event.set()

    def run(self):
        asyncio.run(self._main_loop())

    async def _main_loop(self):
        feed = BinanceFeed(on_price_update=self._on_price_update)
        feed_task = asyncio.create_task(feed.start())

        mode = "PAPER" if config.PAPER_MODE else "LIVE"
        logger.info("Arbitrage engine started in %s mode", mode)

        # In live mode: sync real balance and recover open positions from wallet
        if not config.PAPER_MODE:
            self._sync_live_balance(initial=True)
            self._live_trader.recover_positions(self._client)
            self._last_balance_sync = time.time()

        consecutive_loop_errors = 0
        _MAX_CONSECUTIVE_LOOP_ERRORS = 10

        while not self._stop_event.is_set():
            try:
                bot_state.reset_daily_if_needed()
                await self._run_strategies()
                self._resolve_positions()
                # Periodic USDC balance sync in live mode (every 30s)
                if not config.PAPER_MODE and time.time() - self._last_balance_sync > _BALANCE_SYNC_INTERVAL_S:
                    self._sync_live_balance()
                    self._last_balance_sync = time.time()
                consecutive_loop_errors = 0  # reset on successful iteration
            except Exception as e:
                consecutive_loop_errors += 1
                logger.error("Engine loop error (%d/%d): %s",
                             consecutive_loop_errors, _MAX_CONSECUTIVE_LOOP_ERRORS,
                             e, exc_info=True)
                if consecutive_loop_errors >= _MAX_CONSECUTIVE_LOOP_ERRORS:
                    logger.critical("Too many consecutive loop errors — halting bot")
                    bot_state.set_status("halted", "Too many consecutive errors — manual restart required")
                    self._stop_event.set()
                    break
            await asyncio.sleep(config.CHECK_INTERVAL_S)

        feed.stop()
        feed_task.cancel()
        # Preserve "halted" status (set by kill switch) — don't overwrite with "stopped"
        if bot_state.get().status != "halted":
            bot_state.set_status("stopped")
        s = bot_state.get()
        logger.info("Arbitrage engine stopped (final status=%s halt_reason=%r)",
                    s.status, s.halt_reason)

    def _sync_live_balance(self, initial: bool = False):
        """Fetch real USDC balance from Polymarket and update state."""
        balance = self._client.get_usdc_balance()
        if balance is not None:
            with bot_state._lock:
                bot_state._state.balance = balance
                if initial:
                    if bot_state._state.total_trades == 0:
                        bot_state._state.initial_balance = balance
                    bot_state._state.daily_start_balance = balance
                    # Re-anchor peak to current exchange balance on startup.
                    # The stored peak may differ from actual balance due to
                    # withdrawals or previous sessions — using it as-is would
                    # trigger the drawdown kill switch before the bot does anything.
                    if balance > bot_state._state.peak_balance:
                        bot_state._state.peak_balance = balance
                    else:
                        old_peak = bot_state._state.peak_balance
                        bot_state._state.peak_balance = balance
                        logger.info(
                            "Live balance synced: $%.2f USDC — peak reset from $%.2f to $%.2f "
                            "(prior drawdown was %.1f%%, now anchored to this session)",
                            balance, old_peak, balance,
                            (old_peak - balance) / old_peak * 100 if old_peak else 0,
                        )
                else:
                    if balance > bot_state._state.peak_balance:
                        bot_state._state.peak_balance = balance
            if initial:
                logger.info("Live balance synced: $%.2f USDC (initial=$%.2f)",
                            balance, bot_state._state.initial_balance)
        elif initial:
            logger.warning("Could not sync live balance — using value from trades.json")

    def _resolve_positions(self):
        """Settle paper or live positions depending on mode."""
        if config.PAPER_MODE:
            if self._paper_trader.open_count > 0:
                self._paper_trader.resolve_pending(bot_state.record_trade)
        else:
            if self._live_trader.open_count > 0:
                before = self._live_trader.open_count
                self._live_trader.resolve_pending(bot_state.record_trade)
                if self._live_trader.open_count < before:
                    self._sync_live_balance()

    def _on_price_update(self, symbol: str, price: float, change_pct: float):
        self._current_prices[symbol] = price
        self._price_changes[symbol]  = change_pct
        bot_state.update_prices(symbol, price, change_pct)

    def _active_trader(self):
        return self._paper_trader if config.PAPER_MODE else self._live_trader

    async def _run_strategies(self):
        """Dispatch all enabled strategies with shared context."""
        state = bot_state.get()

        # Kill switch check (applies to all strategies)
        halt = check_kill_switches(bot_state)
        if halt:
            msg = halt_reason_message(halt)
            logger.warning("KILL SWITCH: %s", msg)
            bot_state.set_status("halted", msg)
            self._stop_event.set()
            return

        if state.status == "halted":
            return

        ctx = {
            "current_prices": self._current_prices,
            "price_changes": self._price_changes,
            "paper_trader": self._paper_trader,
            "live_trader": self._live_trader,
            "client": self._client,
            "state": state,
            "last_trade_time": self._last_trade_time,
            "engine": self,
        }

        for strategy in self._strategies:
            if strategy.is_enabled():
                try:
                    await strategy.evaluate(ctx)
                except Exception as e:
                    logger.error("Strategy %s error: %s", strategy.name, e, exc_info=True)


# ── Singleton ─────────────────────────────────────────────────────────────────

_engine: Optional[ArbitrageEngine] = None
_engine_lock = threading.Lock()


def start_bot(paper_mode: bool = True):
    global _engine
    with _engine_lock:
        if _engine is not None and _engine.is_alive():
            logger.warning("Engine already running")
            return

        if not paper_mode and not config.has_live_credentials():
            raise ValueError("Live mode requires POLYMARKET_PK, API_KEY, SECRET, PASSPHRASE in .env")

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

        # Auto-liquidate all positions before stopping
        if config.PAPER_MODE:
            count = _engine._paper_trader.open_count
            if count > 0:
                logger.info("Auto-liquidating %d paper position(s) before stop...", count)
                import bot.paper_trader as _pt
                orig = _pt._MAX_HOLD_S
                _pt._MAX_HOLD_S = 0
                _engine._paper_trader.resolve_pending(bot_state.record_trade)
                _pt._MAX_HOLD_S = orig
        else:
            count = _engine._live_trader.open_count
            if count > 0:
                logger.info("Auto-liquidating %d live position(s) before stop...", count)
                _engine._live_trader.liquidate_all(bot_state.record_trade)
                _engine._sync_live_balance()

        _engine.stop()
    bot_state.set_status("stopped")
    logger.info("Bot stopped")


def is_running() -> bool:
    global _engine
    with _engine_lock:
        return _engine is not None and _engine.is_alive()
