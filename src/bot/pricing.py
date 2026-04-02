"""
Polymarket price fetching — entry midpoints, exit prices, and liquidity checks.

Two separate price paths — entry and exit use different sources deliberately:

  ENTRY — get_midpoints():
    1. CLOB /book mid (real-time, primary when cache is stale)
    2. Gamma API outcomePrices (15s cache, fallback when CLOB unavailable)
    3. Last known mid — stale but stable
    4. 0.50 neutral — absolute fallback

  EXIT — get_exit_mid():
    1. CLOB /book best bid (real-time, NO cache — always fresh)
    2. Last known mid (from prior CLOB fetches)
    X  Gamma API is intentionally excluded from exit pricing.
       Its batch updates (~60s) cause artificial PnL spikes in paper trading.
"""
import logging
import time
from typing import Dict, Optional, Tuple

import config as _cfg
from bot.market_discovery import (
    MarketInfo,
    _parse_json_field,
    _session,
    get_cached_markets,
    CLOB_HOST,
    GAMMA_HOST,
)

logger = logging.getLogger(__name__)

# Midpoint cache: market_id -> {"up_mid": float, "down_mid": float, "fetched_at": float}
_mid_cache: Dict[str, dict] = {}
_MID_CACHE_TTL: int = 15  # re-fetch prices every 15 seconds

# Last known midpoints: symbol -> {"UP": float, "DOWN": float}
_last_known: Dict[str, Dict[str, float]] = {}

# Maximum spread to trust CLOB book midpoint (wider = unreliable)
_MAX_CLOB_SPREAD: float = 0.20
# Maximum spread to trust CLOB book for exit pricing
_MAX_EXIT_SPREAD: float = 0.40
# Maximum order size as fraction of 24h volume
_MAX_ORDER_VOLUME_FRACTION: float = 0.20


def _clob_midpoint(token_id: str) -> Optional[float]:
    """
    Get a real-time midpoint from the CLOB orderbook.
    Only returns a value if the spread is reasonable.
    """
    try:
        resp = _session.get(
            f"{CLOB_HOST}/book",
            params={"token_id": token_id},
            timeout=5,
        )
        if resp.status_code != 200:
            return None

        data = resp.json()
        bids = data.get("bids", [])
        asks = data.get("asks", [])

        if not bids or not asks:
            return None

        best_bid = float(bids[0]["price"])
        best_ask = float(asks[0]["price"])
        spread = best_ask - best_bid

        if spread > _MAX_CLOB_SPREAD:
            logger.debug("CLOB spread %.3f too wide for token %s...", spread, token_id[:12])
            return None

        return (best_bid + best_ask) / 2.0

    except Exception as e:
        logger.debug("CLOB book fetch failed for %s...: %s", token_id[:12], e)
        return None


def _fetch_gamma_prices(market: MarketInfo) -> Tuple[float, float]:
    """Fetch fresh outcomePrices for a specific market from Gamma API."""
    try:
        resp = _session.get(
            f"{GAMMA_HOST}/markets/{market.market_id}",
            timeout=8,
        )
        if resp.status_code == 200:
            m = resp.json()
            prices = _parse_json_field(m.get("outcomePrices"), [])
            outcomes = _parse_json_field(m.get("outcomes"), [])
            if len(prices) >= 2:
                up_idx = 0
                if outcomes and any(k in outcomes[0].upper() for k in ["NO", "LOWER", "BELOW", "NOT"]):
                    up_idx = 1
                down_idx = 1 - up_idx
                return float(prices[up_idx]), float(prices[down_idx])
    except Exception as e:
        logger.debug("Gamma price refresh failed for market %s: %s", market.market_id, e)

    return market.up_mid, market.down_mid


def get_midpoints(symbol: str, btc_price: float = 0, eth_price: float = 0) -> Dict[str, float]:
    """
    Get current UP/DOWN midpoint prices for a symbol.

    Fetch hierarchy:
      1. CLOB /book midpoint  (real-time, primary)
      2. Gamma outcomePrices   (15s cache, fallback)
      3. Last known midpoint   (stale fallback)
      4. 0.50 neutral          (absolute fallback)
    """
    markets = get_cached_markets(symbol)

    if not markets:
        fallback = _last_known.get(symbol, {"UP": 0.50, "DOWN": 0.50})
        logger.debug("[%s] No markets found, using fallback %s", symbol, fallback)
        return fallback

    market = markets[0]
    cache_key = market.market_id

    cached = _mid_cache.get(cache_key)
    if cached and time.time() - cached["fetched_at"] < _MID_CACHE_TTL:
        return {"UP": cached["up_mid"], "DOWN": cached["down_mid"]}

    clob_up = _clob_midpoint(market.up_token_id)

    if clob_up is not None:
        up_mid = clob_up
        down_mid = 1.0 - clob_up
        source = "clob"
    else:
        up_mid, down_mid = _fetch_gamma_prices(market)
        source = "gamma"

    up_mid = max(0.01, min(0.99, up_mid))
    down_mid = max(0.01, min(0.99, down_mid))

    logger.debug(
        "[%s] midpoint from %s: UP=%.4f DOWN=%.4f | market='%s'",
        symbol, source, up_mid, down_mid, market.question[:60],
    )

    result = {"UP": up_mid, "DOWN": down_mid}
    _mid_cache[cache_key] = {"up_mid": up_mid, "down_mid": down_mid, "fetched_at": time.time()}
    _last_known[symbol] = result
    return result


def get_exit_mid(symbol: str, direction: str) -> Optional[float]:
    """
    Get a realistic exit price for selling a position.

    Always fetches fresh CLOB /book data — no cache — and returns:
      - The best bid, when the sell side has meaningful liquidity.
      - The CLOB mid, when the sell side is illiquid.
      - The last known mid, if CLOB unavailable.
      - None, if no price data is available at all.

    Never falls back to the Gamma API.
    """
    markets = get_cached_markets(symbol)
    if not markets:
        return _last_known.get(symbol, {}).get(direction)

    market = markets[0]

    try:
        resp = _session.get(
            f"{CLOB_HOST}/book",
            params={"token_id": market.up_token_id},
            timeout=5,
        )
        if resp.status_code == 200:
            data = resp.json()
            bids = data.get("bids", [])
            asks = data.get("asks", [])

            if bids and asks:
                up_bid = float(bids[0]["price"])
                up_ask = float(asks[0]["price"])
                up_spread = up_ask - up_bid

                if up_spread > _MAX_EXIT_SPREAD:
                    logger.debug("[%s] UP book too wide (%.3f), using fallback", symbol, up_spread)
                else:
                    up_mid = (up_bid + up_ask) / 2.0

                    if symbol not in _last_known:
                        _last_known[symbol] = {}
                    _last_known[symbol]["UP"] = up_mid
                    _last_known[symbol]["DOWN"] = 1.0 - up_mid

                    if direction == "UP":
                        exit_price = up_bid
                        logger.debug(
                            "[%s] Exit UP bid from CLOB: %.4f (mid=%.4f spread=%.3f)",
                            symbol, exit_price, up_mid, up_spread,
                        )
                    else:
                        exit_price = 1.0 - up_ask
                        logger.debug(
                            "[%s] Exit DOWN derived from UP ask: 1-%.4f=%.4f (up_mid=%.4f)",
                            symbol, up_ask, exit_price, up_mid,
                        )

                    return max(0.01, min(0.99, exit_price))

    except Exception as e:
        logger.debug("CLOB exit price fetch failed for %s %s: %s", symbol, direction, e)

    fallback = _last_known.get(symbol, {}).get(direction)
    if fallback is not None:
        logger.debug("[%s] Exit fallback to last known: %.4f", symbol, fallback)
        return fallback

    cached_price = market.up_mid if direction == "UP" else market.down_mid
    logger.warning(
        "[%s] No exit price data for %s — using stale market cache: %.4f",
        symbol, direction, cached_price,
    )
    return max(0.01, min(0.99, cached_price))


def get_market_midpoint(market: MarketInfo) -> Dict[str, float]:
    """
    Fetch UP/DOWN midpoints for a specific market (not the best market for a symbol).

    Used by the strike monotonicity strategy to price individual strike-level markets.
    Falls back through CLOB → Gamma → cached values.
    """
    clob_up = _clob_midpoint(market.up_token_id)

    if clob_up is not None:
        up_mid = clob_up
        down_mid = 1.0 - clob_up
    else:
        up_mid, down_mid = _fetch_gamma_prices(market)

    up_mid = max(0.01, min(0.99, up_mid))
    down_mid = max(0.01, min(0.99, down_mid))

    return {"UP": up_mid, "DOWN": down_mid}


def check_entry_liquidity(symbol: str, direction: str, size_usdc: float) -> dict:
    """
    Gate trades on real market activity rather than CLOB orderbook state.

    Primary check — 24h volume (from Gamma, refreshed every 5 min):
      If the market traded >= MIN_ASK_DEPTH_USDC in the last 24 hours there is
      genuine activity and our order will eventually fill.

    Secondary check — order size sanity:
      The order size must be <= 20% of the 24h volume.
    """
    markets = get_cached_markets(symbol)
    if not markets:
        return {"ok": False, "volume_24h": 0.0, "reason": "no market"}

    market = markets[0]
    vol_24h = market.volume_24h
    min_vol = _cfg.MIN_ASK_DEPTH_USDC
    max_order = vol_24h * _MAX_ORDER_VOLUME_FRACTION

    if vol_24h < min_vol:
        logger.debug("[%s] Liquidity SKIP: vol24h=$%.0f < min=$%.0f", symbol, vol_24h, min_vol)
        return {
            "ok": False,
            "volume_24h": round(vol_24h, 0),
            "reason": f"vol24h ${vol_24h:.0f}<${min_vol:.0f}",
        }

    if size_usdc > max_order:
        logger.debug("[%s] Liquidity SKIP: order $%.2f > 20%% of vol24h $%.0f", symbol, size_usdc, vol_24h)
        return {
            "ok": False,
            "volume_24h": round(vol_24h, 0),
            "reason": f"order ${size_usdc:.0f}>20%% of vol24h",
        }

    logger.debug("[%s] Liquidity OK: %s vol24h=$%.0f order=$%.2f", symbol, direction, vol_24h, size_usdc)
    return {"ok": True, "volume_24h": round(vol_24h, 0), "reason": ""}
