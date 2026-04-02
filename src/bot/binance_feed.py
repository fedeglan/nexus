"""
Real-time Binance price feed via WebSocket.
Maintains rolling price windows for BTC and ETH.
"""
import asyncio
import json
import logging
import time
from collections import deque
from typing import Callable, Dict, Optional, Tuple

import websockets

logger = logging.getLogger(__name__)

BINANCE_WS_URL: str = "wss://stream.binance.com:9443/stream"
WINDOW_SECONDS: int = 30
_MAX_RECONNECT_BACKOFF_S: int = 60


class PriceWindow:
    """Maintains a rolling time-window of prices."""

    def __init__(self, window_seconds: int = WINDOW_SECONDS):
        self._window = window_seconds
        self._prices: deque[Tuple[float, float]] = deque()  # (timestamp, price)

    def add(self, price: float):
        now = time.time()
        self._prices.append((now, price))
        self._evict()

    def _evict(self):
        cutoff = time.time() - self._window
        while self._prices and self._prices[0][0] < cutoff:
            self._prices.popleft()

    @property
    def current(self) -> Optional[float]:
        if not self._prices:
            return None
        return self._prices[-1][1]

    @property
    def oldest(self) -> Optional[float]:
        if not self._prices:
            return None
        self._evict()
        return self._prices[0][1] if self._prices else None

    @property
    def change_pct(self) -> float:
        """Price change % over the window. Positive = up, negative = down."""
        c = self.current
        o = self.oldest
        if c is None or o is None or o == 0:
            return 0.0
        return (c - o) / o * 100


class BinanceFeed:
    """
    Subscribes to BTC and ETH trade streams from Binance.
    Calls `on_price_update(symbol, price, change_pct)` on every tick.
    """

    def __init__(self, on_price_update: Callable[[str, float, float], None]):
        self._cb = on_price_update
        self._windows: Dict[str, PriceWindow] = {
            "BTC": PriceWindow(WINDOW_SECONDS),
            "ETH": PriceWindow(WINDOW_SECONDS),
        }
        self._stop = asyncio.Event()
        self._ws = None

    SYMBOL_MAP = {
        "btcusdt": "BTC",
        "ethusdt": "ETH",
    }

    async def start(self):
        streams = "btcusdt@trade/ethusdt@trade"
        url = f"{BINANCE_WS_URL}?streams={streams}"
        backoff = 1
        while not self._stop.is_set():
            try:
                async with websockets.connect(url, ping_interval=20, ping_timeout=10) as ws:
                    self._ws = ws
                    backoff = 1
                    logger.info("Binance WebSocket connected")
                    async for raw in ws:
                        if self._stop.is_set():
                            break
                        self._handle(raw)
            except websockets.ConnectionClosed:
                logger.warning("Binance WS closed, reconnecting in %ds", backoff)
            except Exception as e:
                logger.error("Binance WS error: %s, reconnecting in %ds", e, backoff)
            if not self._stop.is_set():
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, _MAX_RECONNECT_BACKOFF_S)

    def stop(self):
        self._stop.set()

    def _handle(self, raw: str):
        try:
            msg = json.loads(raw)
            data = msg.get("data", msg)
            stream = msg.get("stream", "")
            sym_key = stream.split("@")[0] if "@" in stream else ""
            symbol = self.SYMBOL_MAP.get(sym_key)
            if symbol is None:
                return
            price = float(data["p"])
            window = self._windows[symbol]
            window.add(price)
            self._cb(symbol, price, window.change_pct)
        except Exception as e:
            logger.warning("Binance _handle error (raw=%r): %s", raw[:120] if raw else "", e)
