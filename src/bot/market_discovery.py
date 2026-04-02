"""
Polymarket market discovery — finds active BTC/ETH price-direction markets.

Queries the Gamma API (primary) and CLOB /sampling-markets (fallback)
to discover currently-tradeable binary outcome markets sorted by
near-term expiry and ATM proximity.
"""
import datetime
import json
import logging
import re
import time
from typing import Dict, List, Optional

import requests

import config as _cfg

logger = logging.getLogger(__name__)

GAMMA_HOST: str = _cfg.GAMMA_PROXY_HOST
CLOB_HOST: str = "https://clob.polymarket.com"

# Shared HTTP session — connection pooling + consistent headers
_session = requests.Session()
_session.headers.update({
    "User-Agent": "polymarket-arb-bot/1.0",
    "Accept": "application/json",
})

# Market cache: symbol -> {"markets": List[MarketInfo], "fetched_at": float}
_market_cache: Dict[str, dict] = {}
_MARKET_CACHE_TTL: int = 300  # refresh market list every 5 minutes

# Direction keywords that indicate price-direction markets
_DIRECTION_KEYWORDS = {"ABOVE", "BELOW", "PRICE", "HIT", "REACH", "DIP", "UP OR DOWN"}


class MarketInfo:
    """Metadata for a single Polymarket binary outcome market."""

    def __init__(
        self,
        market_id: str,
        question: str,
        symbol: str,
        up_token_id: str,
        down_token_id: str,
        up_mid: float,
        down_mid: float,
        volume: float,
        end_date: str,
        volume_24h: float = 0.0,
    ):
        self.market_id = market_id
        self.question = question
        self.symbol = symbol
        self.token_id = up_token_id  # kept for live-mode order placement
        self.up_token_id = up_token_id
        self.down_token_id = down_token_id
        self.up_mid = up_mid
        self.down_mid = down_mid
        self.volume = volume
        self.volume_24h = volume_24h
        self.end_date = end_date

    def __repr__(self) -> str:
        return (
            f"<MarketInfo {self.symbol} '{self.question[:50]}' "
            f"up={self.up_mid:.3f} vol=${self.volume:,.0f} vol24h=${self.volume_24h:,.0f}>"
        )


# ── Helpers ──────────────────────────────────────────────────────────────────


def _parse_json_field(value: object, default: object) -> object:
    """Gamma API returns some fields as JSON strings inside the JSON."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, ValueError):
            return default
    return value if value is not None else default


def _asset_regex(symbol: str) -> re.Pattern:
    if symbol == "BTC":
        return re.compile(r'\bBITCOIN\b|\bBTC\b', re.I)
    return re.compile(r'\bETHEREUM\b|\bETH\b(?!ER)', re.I)


def _sort_key_near_term_atm(m: MarketInfo) -> tuple:
    """Sort markets: short-term first, then closest to 0.50 (ATM)."""
    cutoff_iso = (
        datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7)
    ).strftime("%Y-%m-%dT%H:%M")
    is_short_term = 0 if m.end_date and m.end_date[:16] <= cutoff_iso else 1
    atm_distance = abs(m.up_mid - 0.50)
    return (is_short_term, atm_distance)


def _determine_up_down_indices(
    question: str, outcomes: list, is_dip: bool
) -> tuple[int, int]:
    """Determine which token index maps to UP vs DOWN."""
    up_idx, down_idx = 0, 1
    if is_dip:
        # "Will Bitcoin dip to $63,000?" — YES = price went DOWN
        up_idx, down_idx = 1, 0
    elif outcomes:
        first = outcomes[0].upper()
        if any(k in first for k in ["NO", "LOWER", "BELOW"]):
            up_idx, down_idx = 1, 0
    return up_idx, down_idx


# ── Gamma API discovery ──────────────────────────────────────────────────────


def _fetch_markets_from_gamma(symbol: str) -> List[MarketInfo]:
    """
    Fetch active BTC or ETH daily price-direction markets from Gamma API.

    Strategy: query the *events* endpoint sorted by 24h volume (this is how
    the Polymarket frontend discovers markets).  For each matching event
    ("Bitcoin above ___ on April 1?"), extract individual strike-level markets
    and return them sorted by proximity to 0.50 (ATM first).
    """
    asset_re = _asset_regex(symbol)
    markets: List[MarketInfo] = []

    try:
        resp = _session.get(
            f"{GAMMA_HOST}/events",
            params={
                "active": "true",
                "closed": "false",
                "order": "volume24hr",
                "ascending": "false",
                "tag_slug": "crypto",
                "limit": 50,
            },
            timeout=10,
        )
        if resp.status_code != 200:
            logger.warning("Gamma events API returned %d", resp.status_code)
            return []

        data = resp.json()
        events = data if isinstance(data, list) else data.get("events", [])

        for event in events:
            title = event.get("title", "")
            if not asset_re.search(title):
                continue
            title_upper = title.upper()
            if not any(kw in title_upper for kw in _DIRECTION_KEYWORDS):
                continue

            event_markets = event.get("markets", []) or []
            for m in event_markets:
                if not isinstance(m, dict):
                    continue

                q = m.get("question", "")
                if m.get("closed", False) or not m.get("active", True):
                    continue

                token_ids = _parse_json_field(m.get("clobTokenIds"), [])
                outcome_prices = _parse_json_field(m.get("outcomePrices"), [])
                outcomes = _parse_json_field(m.get("outcomes"), [])

                if len(token_ids) < 2 or len(outcome_prices) < 2:
                    continue

                qu = q.upper()
                is_dip = "DIP" in qu
                up_idx, down_idx = _determine_up_down_indices(q, outcomes, is_dip)

                try:
                    up_mid = float(outcome_prices[up_idx])
                    down_mid = float(outcome_prices[down_idx])
                    volume = float(m.get("volumeNum", 0))
                    vol_24h = float(m.get("volume24hr", 0))
                except (ValueError, TypeError, IndexError):
                    continue

                markets.append(MarketInfo(
                    market_id=m.get("id", ""),
                    question=q,
                    symbol=symbol,
                    up_token_id=token_ids[up_idx],
                    down_token_id=token_ids[down_idx],
                    up_mid=up_mid,
                    down_mid=down_mid,
                    volume=volume,
                    volume_24h=vol_24h,
                    end_date=m.get("endDate", ""),
                ))

    except Exception as e:
        logger.warning("Gamma events API error: %s", e)

    markets.sort(key=_sort_key_near_term_atm)

    if markets:
        logger.info(
            "Found %d active %s markets. ATM: %s (up=%.3f)",
            len(markets), symbol, markets[0].question[:60], markets[0].up_mid,
        )
    else:
        logger.warning("No active %s price-direction markets found on Polymarket.", symbol)

    return markets


# ── CLOB fallback discovery ──────────────────────────────────────────────────


def _fetch_markets_from_clob(symbol: str) -> List[MarketInfo]:
    """
    Fallback market discovery via CLOB /sampling-markets.

    Used when gamma-api.polymarket.com is unreachable (IP block, rate limit, outage).
    /sampling-markets returns only markets with accepting_orders=True — already the
    right filter for "currently tradeable" markets.
    """
    asset_re = _asset_regex(symbol)
    direction_kw = _DIRECTION_KEYWORDS | {"$"}
    markets: List[MarketInfo] = []

    try:
        resp = _session.get(
            f"{CLOB_HOST}/sampling-markets",
            params={"next_cursor": "", "limit": 500},
            timeout=10,
        )
        if resp.status_code != 200:
            logger.warning("CLOB sampling-markets returned %d", resp.status_code)
            return []

        raw_markets = resp.json().get("data", [])

        for m in raw_markets:
            q = m.get("question", "")
            if not asset_re.search(q):
                continue
            qu = q.upper()
            if not any(kw in qu for kw in direction_kw):
                continue
            if not m.get("accepting_orders", False):
                continue

            tokens = m.get("tokens", [])
            if len(tokens) < 2:
                continue

            is_dip = "DIP" in qu
            up_idx, down_idx = 0, 1
            if is_dip:
                up_idx, down_idx = 1, 0
            else:
                first = tokens[0].get("outcome", "").upper()
                if any(k in first for k in ["NO", "LOWER", "BELOW"]):
                    up_idx, down_idx = 1, 0

            try:
                up_mid = float(tokens[up_idx].get("price", 0.5))
                down_mid = float(tokens[down_idx].get("price", 0.5))
            except (ValueError, TypeError, IndexError):
                continue

            markets.append(MarketInfo(
                market_id=m.get("condition_id", ""),
                question=q,
                symbol=symbol,
                up_token_id=str(tokens[up_idx].get("token_id", "")),
                down_token_id=str(tokens[down_idx].get("token_id", "")),
                up_mid=up_mid,
                down_mid=down_mid,
                volume=0.0,
                end_date=m.get("end_date_iso", ""),
            ))

    except Exception as e:
        logger.warning("CLOB sampling-markets error: %s", e)

    markets.sort(key=_sort_key_near_term_atm)

    if markets:
        logger.info(
            "CLOB fallback: found %d active %s markets. Best: %s (up=%.3f)",
            len(markets), symbol, markets[0].question[:60], markets[0].up_mid,
        )
    else:
        logger.warning("CLOB fallback: no active %s price-direction markets found.", symbol)

    return markets


# ── Public API ───────────────────────────────────────────────────────────────


def get_cached_markets(symbol: str) -> List[MarketInfo]:
    """Return cached market list, refreshing if stale. Falls back to CLOB if Gamma fails."""
    entry = _market_cache.get(symbol)
    if entry is None or time.time() - entry["fetched_at"] > _MARKET_CACHE_TTL:
        markets = _fetch_markets_from_gamma(symbol)
        if not markets:
            markets = _fetch_markets_from_clob(symbol)
        _market_cache[symbol] = {"markets": markets, "fetched_at": time.time()}
    return _market_cache[symbol]["markets"]


def get_best_market(symbol: str) -> Optional[MarketInfo]:
    """Return the best (near-term, ATM) market for a symbol, or None."""
    markets = get_cached_markets(symbol)
    return markets[0] if markets else None


def get_active_markets(min_volume: float = 50000) -> List[MarketInfo]:
    """Return active markets above a minimum lifetime volume."""
    markets: List[MarketInfo] = []
    for symbol in ["BTC", "ETH"]:
        markets.extend(m for m in get_cached_markets(symbol) if m.volume >= min_volume)
    return markets
