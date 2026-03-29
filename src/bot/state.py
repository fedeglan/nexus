"""
Shared, thread-safe bot state.
All modules read/write via the singleton `bot_state`.
"""
import json
import os
import threading
from datetime import datetime, timezone
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

DATA_FILE = os.path.join(os.path.dirname(__file__), "../../data/trades.json")


@dataclass
class Trade:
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

    # Live prices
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
        return self.balance - self.initial_balance

    @property
    def total_pnl_pct(self) -> float:
        if self.initial_balance == 0:
            return 0.0
        return (self.balance - self.initial_balance) / self.initial_balance * 100

    @property
    def win_rate(self) -> float:
        if self.total_trades == 0:
            return 0.0
        return self.wins / self.total_trades * 100

    @property
    def drawdown(self) -> float:
        if self.peak_balance == 0:
            return 0.0
        return (self.peak_balance - self.balance) / self.peak_balance

    @property
    def daily_pnl(self) -> float:
        return self.balance - self.daily_start_balance

    @property
    def daily_pnl_pct(self) -> float:
        if self.daily_start_balance == 0:
            return 0.0
        return (self.balance - self.daily_start_balance) / self.daily_start_balance


class StateManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._state = BotState()
        self._trade_counter = 0
        self._load_from_disk()

    def _load_from_disk(self):
        os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r") as f:
                    data = json.load(f)
                self._state.balance = data.get("balance", self._state.initial_balance)
                self._state.initial_balance = data.get("initial_balance", self._state.initial_balance)
                self._state.peak_balance = data.get("peak_balance", self._state.balance)
                self._state.total_trades = data.get("total_trades", 0)
                self._state.wins = data.get("wins", 0)
                self._state.losses = data.get("losses", 0)
                self._trade_counter = self._state.total_trades
                raw_trades = data.get("trades", [])
                self._state.trades = [Trade(**t) for t in raw_trades[-500:]]  # keep last 500
                self._state.pnl_history = data.get("pnl_history", [])[-500:]
            except Exception:
                pass

    def _save_to_disk(self):
        try:
            os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
            data = {
                "balance": self._state.balance,
                "initial_balance": self._state.initial_balance,
                "peak_balance": self._state.peak_balance,
                "total_trades": self._state.total_trades,
                "wins": self._state.wins,
                "losses": self._state.losses,
                "trades": [asdict(t) for t in self._state.trades[-500:]],
                "pnl_history": self._state.pnl_history[-500:],
            }
            with open(DATA_FILE, "w") as f:
                json.dump(data, f)
        except Exception:
            pass

    def get(self) -> BotState:
        with self._lock:
            return self._state

    def reset(self, initial_balance: float):
        with self._lock:
            self._state = BotState(
                balance=initial_balance,
                initial_balance=initial_balance,
                peak_balance=initial_balance,
                daily_start_balance=initial_balance,
                daily_reset_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            )
            self._trade_counter = 0
        self._save_to_disk()

    def update_prices(self, symbol: str, price: float, change_30s: float):
        with self._lock:
            if symbol == "BTC":
                self._state.btc_price = price
                self._state.btc_change_30s = change_30s
            else:
                self._state.eth_price = price
                self._state.eth_change_30s = change_30s

    def set_status(self, status: str, reason: str = ""):
        with self._lock:
            self._state.status = status
            self._state.halt_reason = reason
            if status in ("paper", "live"):
                self._state.started_at = datetime.now(timezone.utc).isoformat()

    def record_trade(self, trade: Trade):
        with self._lock:
            self._state.trades.append(trade)
            self._state.total_trades += 1
            if trade.win:
                self._state.wins += 1
            else:
                self._state.losses += 1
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


# Singleton
bot_state = StateManager()
