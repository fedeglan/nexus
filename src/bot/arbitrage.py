"""
Edge detection logic for Polymarket latency arbitrage.

Core idea:
  - Binance price moves sharply in N seconds
  - Polymarket's contract odds haven't updated yet (~2.7s lag)
  - The "true" probability of the outcome can be estimated from the price move
  - If the estimated probability diverges from Polymarket's price by > threshold → trade
"""
import math
from typing import Tuple, Optional

import config


def _logistic(x: float, k: float | None = None) -> float:
    """Sigmoid: maps a value in (-inf, +inf) to (0, 1), clipped for numerical stability."""
    if k is None:
        k = config.SIGMOID_K
    raw = 1.0 / (1.0 + math.exp(-k * x))
    return max(1e-9, min(1.0 - 1e-9, raw))


def implied_probability(price_change_pct: float, direction: str) -> float:
    """
    Map a raw price move % to an implied probability for a binary contract.

    A 0% change → 50% probability.
    A +0.5% move → ~73% probability that contract resolves "UP".
    A -0.5% move → ~73% probability that contract resolves "DOWN".

    Args:
        price_change_pct: percentage change over rolling window (e.g. 0.5 = +0.5%)
        direction: "UP" or "DOWN" — which side of the contract we're evaluating

    Returns:
        Probability in [0, 1]
    """
    # Normalize: SIGMOID_SCALE% move → 1.0 unit; small moves (<0.1%) stay near 50%
    norm = price_change_pct / config.SIGMOID_SCALE
    p_up = _logistic(norm)
    if direction == "UP":
        return p_up
    else:
        return 1.0 - p_up


def calculate_edge(
    price_change_pct: float,
    market_mid: float,
    direction: str,
) -> float:
    """
    Calculate the arbitrage edge for a given direction.

    Edge = implied_probability - market_mid_price

    Positive edge on the UP side means: the contract is underpriced for UP.
    Negative edge means the contract is overpriced.

    Args:
        price_change_pct: % change on Binance over the last 30s
        market_mid: current Polymarket midpoint price (0..1)
        direction: "UP" or "DOWN"

    Returns:
        Edge in probability units. Positive → worth buying.
    """
    imp = implied_probability(price_change_pct, direction)
    return imp - market_mid


def find_best_opportunity(
    price_change_pct: float,
    up_mid: float,
    down_mid: float,
    edge_threshold: float,
) -> Optional[Tuple[str, float]]:
    """
    Given current Binance move and Polymarket mids, find the best trade.

    Returns:
        (direction, edge) if edge > threshold, else None
    """
    edge_up = calculate_edge(price_change_pct, up_mid, "UP")
    edge_down = calculate_edge(price_change_pct, down_mid, "DOWN")

    best_edge = max(edge_up, edge_down)
    best_dir = "UP" if edge_up >= edge_down else "DOWN"

    if best_edge > edge_threshold:
        return best_dir, best_edge

    return None
