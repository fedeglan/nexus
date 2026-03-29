"""
Configuration management for the Polymarket Arbitrage Bot.
All settings load from environment variables with safe defaults.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# --- Polymarket credentials (required for live mode) ---
POLYMARKET_PK: str = os.getenv("POLYMARKET_PK", "")
POLYMARKET_API_KEY: str = os.getenv("POLYMARKET_API_KEY", "")
POLYMARKET_SECRET: str = os.getenv("POLYMARKET_SECRET", "")
POLYMARKET_PASSPHRASE: str = os.getenv("POLYMARKET_PASSPHRASE", "")
POLYMARKET_HOST: str = os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com")

# --- Trading parameters ---
INITIAL_BALANCE: float = float(os.getenv("INITIAL_BALANCE", "300.0"))
EDGE_THRESHOLD: float = float(os.getenv("EDGE_THRESHOLD", "0.03"))   # 3% minimum edge
MAX_POSITION_PCT: float = float(os.getenv("MAX_POSITION_PCT", "0.08"))  # 8% of portfolio max
MIN_MARKET_LIQUIDITY: float = float(os.getenv("MIN_MARKET_LIQUIDITY", "50000"))  # $50k

# --- Risk management ---
DAILY_LOSS_LIMIT: float = float(os.getenv("DAILY_LOSS_LIMIT", "0.20"))    # -20% daily halt
TOTAL_DRAWDOWN_KILL: float = float(os.getenv("TOTAL_DRAWDOWN_KILL", "0.40"))  # -40% total halt
KELLY_CAP: float = float(os.getenv("KELLY_CAP", "0.5"))                   # max Kelly fraction

# --- Mode ---
PAPER_MODE: bool = os.getenv("PAPER_MODE", "true").lower() != "false"

# --- Binance WebSocket ---
BINANCE_WS_URL: str = "wss://stream.binance.com:9443/ws"
BINANCE_SYMBOLS: list = ["btcusdt", "ethusdt"]
PRICE_WINDOW_SECONDS: int = 30   # rolling window for change calculation

# --- Bot timing ---
CHECK_INTERVAL_S: float = 0.5    # how often to check for opportunities
SLIPPAGE_PCT: float = 0.007      # 0.7% simulated slippage in paper mode

def has_live_credentials() -> bool:
    """True if all credentials needed for live trading are set."""
    return bool(POLYMARKET_PK and POLYMARKET_API_KEY and POLYMARKET_SECRET and POLYMARKET_PASSPHRASE)
