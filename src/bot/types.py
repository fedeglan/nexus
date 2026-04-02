"""
Shared data types for the trading bot.

Extracted to break circular imports between state, paper_trader, and live_trader.
"""
from dataclasses import dataclass


@dataclass
class Trade:
    """A resolved (closed) trade record."""
    id: int
    timestamp: str
    symbol: str          # BTC or ETH
    direction: str       # UP or DOWN
    size_usdc: float
    entry_prob: float    # Polymarket price when we entered
    exit_prob: float     # Polymarket price when we exited (or settlement)
    pnl: float
    win: bool
    resolved: bool = False
    market_id: str = ""
    contract_name: str = ""
    strategy: str = "latency_arb"


@dataclass
class QuantLogEntry:
    """One evaluation cycle from the engine — captures all quant decision data."""
    timestamp: str           # HH:MM:SS
    symbol: str              # BTC or ETH
    price_change_pct: float  # Binance 30s price change
    up_mid: float            # Polymarket UP midpoint
    down_mid: float          # Polymarket DOWN midpoint
    implied_up: float        # Logistic-implied UP probability
    implied_down: float      # Logistic-implied DOWN probability
    edge_up: float           # implied_up - up_mid
    edge_down: float         # implied_down - down_mid
    decision: str            # "TRADE" or "SKIP"
    reason: str              # e.g. "below threshold", "throttle", "open position"
    direction: str = ""      # UP or DOWN (only when TRADE)
    size_usdc: float = 0.0
    kelly_frac: float = 0.0  # raw kelly fraction
    half_kelly: float = 0.0  # after 0.5x safety scaling
    strategy: str = "latency_arb"


@dataclass
class StrikeArbLogEntry:
    """One evaluation cycle from the strike monotonicity scanner."""
    timestamp: str
    symbol: str
    strategy: str = "strike_mono"
    expiry: str = ""            # YYYY-MM-DD
    low_strike: float = 0.0
    high_strike: float = 0.0
    low_prob: float = 0.0       # P(above low strike) — should be higher
    high_prob: float = 0.0      # P(above high strike)
    violation_edge: float = 0.0 # high_prob - low_prob (positive = violation)
    decision: str = "SKIP"
    reason: str = ""
    size_usdc: float = 0.0
