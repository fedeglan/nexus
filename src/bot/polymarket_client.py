"""
Polymarket CLOB API client.
In paper mode, write operations are no-ops.
In live mode, requires POLYMARKET_PK, POLYMARKET_API_KEY, etc.
"""
import logging
import random
from typing import List, Optional, Dict
import requests

logger = logging.getLogger(__name__)

POLYMARKET_CLOB_HOST = "https://clob.polymarket.com"
POLYMARKET_GAMMA_HOST = "https://gamma-api.polymarket.com"


class MarketInfo:
    def __init__(self, question: str, symbol: str, direction: str,
                 token_id: str, up_mid: float, down_mid: float, volume: float):
        self.question = question
        self.symbol = symbol       # BTC or ETH
        self.direction = direction  # UP or DOWN
        self.token_id = token_id
        self.up_mid = up_mid
        self.down_mid = down_mid
        self.volume = volume


def _fetch_active_markets() -> List[MarketInfo]:
    """
    Fetch active short-duration BTC/ETH up/down markets from Polymarket.
    Falls back to simulated markets if API is unreachable.
    """
    try:
        resp = requests.get(
            f"{POLYMARKET_GAMMA_HOST}/markets",
            params={
                "active": "true",
                "closed": "false",
                "limit": 50,
                "tag_slug": "crypto",
            },
            timeout=5,
        )
        if resp.status_code == 200:
            markets = []
            for m in resp.json().get("markets", []):
                q = m.get("question", "").upper()
                if not any(k in q for k in ["BTC", "ETH", "BITCOIN", "ETHEREUM"]):
                    continue
                if not any(k in q for k in ["HIGHER", "LOWER", "UP", "DOWN"]):
                    continue
                symbol = "BTC" if any(k in q for k in ["BTC", "BITCOIN"]) else "ETH"
                up_token = None
                down_token = None
                for outcome in m.get("outcomes", []):
                    name = outcome.get("name", "").upper()
                    if "HIGHER" in name or "UP" in name or "YES" in name:
                        up_token = outcome.get("clobTokenId")
                    elif "LOWER" in name or "DOWN" in name or "NO" in name:
                        down_token = outcome.get("clobTokenId")
                if up_token and down_token:
                    markets.append(MarketInfo(
                        question=m.get("question", ""),
                        symbol=symbol,
                        direction="UP",
                        token_id=up_token,
                        up_mid=float(m.get("outcomePrices", [0.5, 0.5])[0]),
                        down_mid=float(m.get("outcomePrices", [0.5, 0.5])[1]),
                        volume=float(m.get("volume", 0)),
                    ))
            if markets:
                return markets
    except Exception as e:
        logger.warning("Could not fetch Polymarket markets: %s", e)

    # Fallback: return simulated markets
    return _simulated_markets()


def _simulated_markets() -> List[MarketInfo]:
    """Return fake markets for paper trading when Polymarket API is unreachable."""
    return [
        MarketInfo(
            question="Will BTC be higher in 15 minutes?",
            symbol="BTC",
            direction="UP",
            token_id="sim-btc-up",
            up_mid=0.50,
            down_mid=0.50,
            volume=150000,
        ),
        MarketInfo(
            question="Will ETH be higher in 15 minutes?",
            symbol="ETH",
            direction="UP",
            token_id="sim-eth-up",
            up_mid=0.50,
            down_mid=0.50,
            volume=80000,
        ),
    ]


def get_active_markets(min_volume: float = 50000) -> List[MarketInfo]:
    """Return active markets with sufficient liquidity."""
    markets = _fetch_active_markets()
    return [m for m in markets if m.volume >= min_volume]


def get_midpoints(symbol: str, btc_price: float = 0, eth_price: float = 0) -> Dict[str, float]:
    """
    Get current UP/DOWN midpoint prices for a symbol.
    In simulation, adds small noise around 0.50.
    """
    try:
        # In a real implementation this would query the CLOB order book
        # For now, simulate realistic market prices with slight noise
        base = 0.50 + random.gauss(0, 0.02)
        base = max(0.30, min(0.70, base))
        return {"UP": round(base, 3), "DOWN": round(1 - base, 3)}
    except Exception:
        return {"UP": 0.50, "DOWN": 0.50}


class PolymarketClient:
    """
    Thin wrapper. In paper mode, place_order is a no-op.
    In live mode, uses py-clob-client (requires credentials).
    """

    def __init__(self, paper_mode: bool = True):
        self.paper_mode = paper_mode
        self._live_client = None
        if not paper_mode:
            self._init_live()

    def _init_live(self):
        try:
            from py_clob_client.client import ClobClient
            from py_clob_client.constants import POLYGON
            import config as cfg
            self._live_client = ClobClient(
                host=cfg.POLYMARKET_HOST,
                key=cfg.POLYMARKET_PK,
                chain_id=POLYGON,
                creds={
                    "apiKey": cfg.POLYMARKET_API_KEY,
                    "secret": cfg.POLYMARKET_SECRET,
                    "passphrase": cfg.POLYMARKET_PASSPHRASE,
                },
            )
            logger.info("Polymarket live client initialized")
        except Exception as e:
            logger.error("Failed to init live Polymarket client: %s", e)
            self._live_client = None

    def place_order(self, token_id: str, side: str, size_usdc: float, price: float) -> Optional[str]:
        """
        Place a market order.
        Returns order ID or None on failure.
        In paper mode, always returns a simulated ID.
        """
        if self.paper_mode:
            return f"paper-{token_id[:8]}-{side}"

        if self._live_client is None:
            logger.error("Live client not initialized — cannot place order")
            return None

        try:
            from py_clob_client.order_builder.constants import BUY
            order = self._live_client.create_and_post_order({
                "token_id": token_id,
                "price": price,
                "size": size_usdc / price,  # shares = USDC / price
                "side": BUY,
                "fee_rate_bps": 0,
                "nonce": 0,
            })
            return order.get("orderID")
        except Exception as e:
            logger.error("Order placement failed: %s", e)
            return None
