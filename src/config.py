"""
Configuration management for the Polymarket Arbitrage Bot.
Infrastructure settings load from environment variables.
Trading parameters use hardcoded defaults and are configurable at runtime via the API.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# --- Infrastructure (from .env) ---
POLYMARKET_HOST: str = os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com")
GAMMA_PROXY_HOST: str = os.getenv("GAMMA_PROXY_HOST", "https://gamma-api.polymarket.com")
POLYGON_RPC_URL: str = os.getenv("POLYGON_RPC_URL", "https://1rpc.io/matic")
API_SECRET: str = os.getenv("API_SECRET", "")

# --- Polymarket credentials (set at runtime via Settings UI) ---
# Only the private key is needed; API creds are derived automatically.
POLYMARKET_PK: str = ""

# --- Trading parameters (runtime-configurable via Command tab) ---
INITIAL_BALANCE: float = 300.0
EDGE_THRESHOLD: float = 0.03
MAX_POSITION_PCT: float = 0.08
MIN_ASK_DEPTH_USDC: float = 1000.0
MIN_PRICE_CHANGE_PCT: float = 0.01

# --- Sigmoid calibration ---
SIGMOID_K: float = 4.0
SIGMOID_SCALE: float = 2.0
EDGE_CONFIDENCE: float = 0.5

# --- Risk management ---
DAILY_LOSS_LIMIT: float = 0.20
TOTAL_DRAWDOWN_KILL: float = 0.40
KELLY_CAP: float = 0.5

# --- Strategy enable/disable ---
LATENCY_ARB_ENABLED: bool = True
STRIKE_MONO_ENABLED: bool = False

# --- Strike Monotonicity parameters ---
SM_MIN_VIOLATION_EDGE: float = 0.03   # minimum edge to trade a violation
SM_SCAN_INTERVAL_S: float = 30.0      # seconds between scans
SM_MAX_POSITION_PCT: float = 0.06     # max position as % of balance per spread
SM_MAX_SPREAD_WIDTH: float = 10000.0  # max $ distance between strikes

# --- Mode ---
PAPER_MODE: bool = True

# --- Bot timing (not runtime-configurable) ---
CHECK_INTERVAL_S: float = 0.5
SLIPPAGE_PCT: float = 0.007


def sanitize_hex(value: str) -> str:
    """Strip 0x prefix and surrounding whitespace from a hex string."""
    return value.strip().removeprefix("0x").removeprefix("0X").strip()


def has_live_credentials() -> bool:
    """True if the private key needed for live trading is set."""
    return bool(POLYMARKET_PK)
