"""
Shared, thread-safe bot state.
All modules read/write via the singleton `bot_state`.
Maintains separate state for paper and live modes.
"""
import json
import logging
import os
import threading
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Dict, List, Optional

from typing import Union
from bot.types import QuantLogEntry, StrikeArbLogEntry, Trade

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(__file__), "../../data")
LIVE_FILE = os.path.join(DATA_DIR, "trades_live.json")
PAPER_FILE = os.path.join(DATA_DIR, "trades_paper.json")


@dataclass
class BotState:
    # Financials
    balance: float = 300.0
    initial_balance: float = 300.0
    peak_balance: float = 300.0
    daily_start_balance: float = 300.0
    daily_reset_date: str = ""

    # Metrics
    total_trades: int = 0
    wins: int = 0
    losses: int = 0

    # Status
    status: str = "stopped"   # stopped | paper | live | halted
    halt_reason: str = ""
    started_at: Optional[str] = None

    # Live prices (shared across modes)
    btc_price: float = 0.0
    eth_price: float = 0.0
    btc_change_30s: float = 0.0
    eth_change_30s: float = 0.0

    # Trades list (runtime only, also persisted)
    trades: List[Trade] = field(default_factory=list)

    # PnL history for chart
    pnl_history: List[dict] = field(default_factory=list)  # [{ts, balance}]

    @property
    def total_pnl(self) -> float:
        if self.status == "live":
            return sum(t.pnl for t in self.trades if t.resolved)
        return self.balance - self.initial_balance

    @property
    def total_pnl_pct(self) -> float:
        if self.initial_balance == 0:
            return 0.0
        return self.total_pnl / self.initial_balance * 100

    @property
    def win_rate(self) -> float:
        if self.total_trades == 0:
            return 0.0
        return self.wins / self.total_trades * 100

    @property
    def drawdown(self) -> float:
        if self.peak_balance == 0:
            return 0.0
        return max(0, (self.peak_balance - self.balance) / self.peak_balance)

    @property
    def daily_pnl(self) -> float:
        return self.balance - self.daily_start_balance

    @property
    def daily_pnl_pct(self) -> float:
        if self.daily_start_balance == 0:
            return 0.0
        return (self.balance - self.daily_start_balance) / self.daily_start_balance

    def to_dict(self) -> dict:
        """Serialize to JSON-safe dict for API responses."""
        return {
            "status": self.status,
            "halt_reason": self.halt_reason,
            "started_at": self.started_at,
            "balance": round(self.balance, 2),
            "initial_balance": round(self.initial_balance, 2),
            "peak_balance": round(self.peak_balance, 2),
            "total_pnl": round(self.total_pnl, 4),
            "total_pnl_pct": round(self.total_pnl_pct, 2),
            "win_rate": round(self.win_rate, 1),
            "total_trades": self.total_trades,
            "wins": self.wins,
            "losses": self.losses,
            "drawdown": round(self.drawdown * 100, 2),
            "daily_pnl": round(self.daily_pnl, 4),
            "daily_pnl_pct": round(self.daily_pnl_pct * 100, 2),
            "btc_price": self.btc_price,
            "btc_change": round(self.btc_change_30s, 4),
            "eth_price": self.eth_price,
            "eth_change": round(self.eth_change_30s, 4),
        }


_QUANT_LOG_MAX = 100


class StateManager:
    """
    Maintains separate BotState for paper and live modes.
    The active state is determined by the current mode.
    Prices are shared across both states.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._paper_state = BotState()
        self._live_state = BotState()
        self._state = self._paper_state  # active pointer
        self._trade_counter = 0
        self._quant_log: List[QuantLogEntry] = []
        self._quant_seq = 0  # monotonic counter for quant log entries
        self._load_all()

    def _load_state_from_file(self, filepath: str, state: BotState):
        if not os.path.exists(filepath):
            return
        try:
            with open(filepath, "r") as f:
                data = json.load(f)
            state.balance = data.get("balance", state.initial_balance)
            state.initial_balance = data.get("initial_balance", state.initial_balance)
            state.peak_balance = data.get("peak_balance", state.balance)
            state.total_trades = data.get("total_trades", 0)
            state.wins = data.get("wins", 0)
            state.losses = data.get("losses", 0)
            raw_trades = data.get("trades", [])
            state.trades = [Trade(**t) for t in raw_trades[-500:]]
            state.pnl_history = data.get("pnl_history", [])[-500:]
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.warning("Failed to load state from %s: %s", filepath, e)

    def _load_all(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        self._load_state_from_file(PAPER_FILE, self._paper_state)
        self._load_state_from_file(LIVE_FILE, self._live_state)
        self._trade_counter = max(self._paper_state.total_trades,
                                   self._live_state.total_trades)

    def _save_state_to_file(self, filepath: str, state: BotState):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            data = {
                "balance": state.balance,
                "initial_balance": state.initial_balance,
                "peak_balance": state.peak_balance,
                "total_trades": state.total_trades,
                "wins": state.wins,
                "losses": state.losses,
                "trades": [asdict(t) for t in state.trades[-500:]],
                "pnl_history": state.pnl_history[-500:],
            }
            # Atomic write: write to temp file, then rename (prevents corruption on crash)
            tmp_path = filepath + ".tmp"
            with open(tmp_path, "w") as f:
                json.dump(data, f)
            os.replace(tmp_path, filepath)  # atomic on POSIX
        except (OSError, TypeError) as e:
            logger.warning("Failed to save state to %s: %s", filepath, e)

    def _save_to_disk(self):
        """Save the currently active state to the correct file.
        Uses the state pointer (not the status string) to decide the target file,
        so that a reset while 'stopped' still writes to the right mode's file."""
        if self._state is self._live_state:
            self._save_state_to_file(LIVE_FILE, self._live_state)
        else:
            self._save_state_to_file(PAPER_FILE, self._paper_state)

    def get(self) -> BotState:
        with self._lock:
            return self._state

    def set_status(self, status: str, reason: str = ""):
        with self._lock:
            # Switch active state pointer based on mode
            if status == "live":
                self._state = self._live_state
            elif status == "paper":
                self._state = self._paper_state
            # else (stopped, halted): keep current pointer

            self._state.status = status
            self._state.halt_reason = reason
            if status in ("paper", "live"):
                self._state.started_at = datetime.now(timezone.utc).isoformat()

    def reset(self, initial_balance: Optional[float] = None) -> None:
        """Reset the currently active mode's state."""
        with self._lock:
            if initial_balance is None:
                initial_balance = self._state.initial_balance
            old_status = self._state.status
            prices = (self._state.btc_price, self._state.eth_price,
                      self._state.btc_change_30s, self._state.eth_change_30s)

            new_state = BotState(
                balance=initial_balance,
                initial_balance=initial_balance,
                peak_balance=initial_balance,
                daily_start_balance=initial_balance,
                daily_reset_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                status=old_status,
                btc_price=prices[0], eth_price=prices[1],
                btc_change_30s=prices[2], eth_change_30s=prices[3],
            )

            if old_status == "live" or (old_status == "stopped" and self._state is self._live_state):
                self._live_state = new_state
                self._state = self._live_state
            else:
                self._paper_state = new_state
                self._state = self._paper_state
        self._save_to_disk()

    def update_prices(self, symbol: str, price: float, change_30s: float):
        with self._lock:
            # Update prices on BOTH states so they're available regardless of mode
            for s in (self._paper_state, self._live_state):
                if symbol == "BTC":
                    s.btc_price = price
                    s.btc_change_30s = change_30s
                else:
                    s.eth_price = price
                    s.eth_change_30s = change_30s

    def record_trade(self, trade: Trade):
        with self._lock:
            self._state.trades.append(trade)
            self._state.total_trades += 1
            if trade.win:
                self._state.wins += 1
            else:
                self._state.losses += 1
            # In live mode, balance comes from exchange sync — don't modify here.
            if self._state.status != "live":
                self._state.balance += trade.pnl
            if self._state.balance > self._state.peak_balance:
                self._state.peak_balance = self._state.balance
            self._state.pnl_history.append({
                "ts": trade.timestamp,
                "balance": round(self._state.balance, 4),
            })
        self._save_to_disk()

    def reset_daily_if_needed(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._lock:
            if self._state.daily_reset_date != today:
                self._state.daily_start_balance = self._state.balance
                self._state.daily_reset_date = today

    def next_trade_id(self) -> int:
        with self._lock:
            self._trade_counter += 1
            return self._trade_counter

    def push_quant_log(self, entry: Union[QuantLogEntry, StrikeArbLogEntry]):
        with self._lock:
            self._quant_seq += 1
            self._quant_log.append(entry)
            if len(self._quant_log) > _QUANT_LOG_MAX:
                self._quant_log = self._quant_log[-_QUANT_LOG_MAX:]

    def get_quant_log(self) -> list:
        with self._lock:
            return list(self._quant_log)

    def get_quant_log_since(self, last_seq: int) -> tuple:
        """Return (new_entries, current_seq). Only entries added after last_seq."""
        with self._lock:
            current = self._quant_seq
            count = current - last_seq
            if count <= 0:
                return [], current
            # count = how many entries were added since last_seq
            # but the buffer may have fewer (capped at _QUANT_LOG_MAX)
            available = min(count, len(self._quant_log))
            return list(self._quant_log[-available:]), current


# Singleton
bot_state = StateManager()
