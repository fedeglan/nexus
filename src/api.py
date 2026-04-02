"""
NEXUS Trading Terminal — FastAPI Backend
REST + WebSocket API for the React frontend.
"""
import asyncio
import logging
import os
import time
from collections import deque
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

import config
from bot.state import bot_state
from bot.engine import start_bot, stop_bot, is_running, _engine


# ── In-memory log handler ─────────────────────────────────────────────────────

class MemoryLogHandler(logging.Handler):
    """Stores last N log records in a deque for the /api/logs endpoint."""

    def __init__(self, capacity: int = 500):
        super().__init__()
        self._records: deque[dict] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord):
        self._records.append({
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).strftime("%H:%M:%S"),
            "level": record.levelname,
            "name": record.name,
            "message": self.format(record),
        })

    def get_entries(self, limit: int = 200) -> List[dict]:
        return list(self._records)[-limit:]


_mem_handler = MemoryLogHandler(500)
_mem_handler.setFormatter(logging.Formatter("%(message)s"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logging.getLogger().addHandler(_mem_handler)

logger = logging.getLogger(__name__)

app = FastAPI(title="NEXUS Trading Terminal", version="3.0.0")

# ── Auth dependency ────────────────────────────────────────────────────────────

_bearer_scheme = HTTPBearer(auto_error=False)


def verify_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> None:
    """Require Bearer token for sensitive endpoints when API_SECRET is set."""
    if not config.API_SECRET:
        return
    if credentials is None or credentials.credentials != config.API_SECRET:
        raise HTTPException(status_code=401, detail="Invalid or missing API token")


# ── CORS ───────────────────────────────────────────────────────────────────────

_cors_env = os.getenv("CORS_ORIGINS", "")
_ALLOWED_ORIGINS = [o.strip() for o in _cors_env.split(",") if o.strip()] if _cors_env else ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Pydantic models for request bodies ──────────────────────────────────────

class StartRequest(BaseModel):
    paper_mode: bool = True
    paper_balance: Optional[float] = None

class ConfigRequest(BaseModel):
    edge_threshold: Optional[float] = None
    max_position_pct: Optional[float] = None
    daily_loss_limit: Optional[float] = None
    total_drawdown_kill: Optional[float] = None
    min_price_change_pct: Optional[float] = None
    min_ask_depth_usdc: Optional[float] = None
    kelly_cap: Optional[float] = None
    sigmoid_k: Optional[float] = None
    sigmoid_scale: Optional[float] = None
    edge_confidence: Optional[float] = None
    initial_balance: Optional[float] = None
    # Strategy enable/disable
    latency_arb_enabled: Optional[bool] = None
    strike_mono_enabled: Optional[bool] = None
    # Strike Monotonicity parameters
    sm_min_violation_edge: Optional[float] = None
    sm_scan_interval_s: Optional[float] = None
    sm_max_position_pct: Optional[float] = None
    sm_max_spread_width: Optional[float] = None

class ResetRequest(BaseModel):
    initial_balance: Optional[float] = None

class CredentialsRequest(BaseModel):
    polymarket_pk: str = ""


# ── REST Endpoints ──────────────────────────────────────────────────────────

@app.get("/api/state")
def get_state():
    """Full bot state + open positions."""
    s = bot_state.get()
    positions = _get_positions()
    return {
        **s.to_dict(),
        "positions": positions,
    }


@app.get("/api/trades")
def get_trades(win: Optional[bool] = None, strategy: Optional[str] = None):
    """Resolved trades, optionally filtered by win/loss and strategy."""
    s = bot_state.get()
    trades = [asdict(t) for t in reversed(s.trades[-500:])]
    if win is not None:
        trades = [t for t in trades if t["win"] == win]
    if strategy is not None:
        trades = [t for t in trades if t.get("strategy") == strategy]
    return {"trades": trades}


@app.get("/api/quant-log")
def get_quant_log():
    """Last 100 quant decision log entries."""
    entries = bot_state.get_quant_log()
    return {"entries": [asdict(e) for e in entries]}


@app.get("/api/pnl-history")
def get_pnl_history(timeframe: str = "all"):
    """PnL history for chart, optionally filtered by timeframe."""
    s = bot_state.get()
    history = s.pnl_history

    if timeframe != "all" and history:
        SECONDS_PER_HOUR = 3600
        cutoff_map = {
            "1h": SECONDS_PER_HOUR,
            "4h": SECONDS_PER_HOUR * 4,
            "1d": SECONDS_PER_HOUR * 24,
            "1w": SECONDS_PER_HOUR * 24 * 7,
        }
        cutoff_s = cutoff_map.get(timeframe, 0)
        if cutoff_s:
            cutoff_ts = datetime.now(timezone.utc).timestamp() - cutoff_s
            history = [h for h in history if _parse_ts(h.get("ts", "")) >= cutoff_ts]

    return {"history": history, "initial_balance": s.initial_balance}


@app.get("/api/config")
def get_config():
    """Current configuration values."""
    return {
        "edge_threshold": config.EDGE_THRESHOLD,
        "max_position_pct": config.MAX_POSITION_PCT,
        "daily_loss_limit": config.DAILY_LOSS_LIMIT,
        "total_drawdown_kill": config.TOTAL_DRAWDOWN_KILL,
        "min_price_change_pct": config.MIN_PRICE_CHANGE_PCT,
        "min_ask_depth_usdc": config.MIN_ASK_DEPTH_USDC,
        "kelly_cap": config.KELLY_CAP,
        "sigmoid_k": config.SIGMOID_K,
        "sigmoid_scale": config.SIGMOID_SCALE,
        "edge_confidence": config.EDGE_CONFIDENCE,
        "initial_balance": config.INITIAL_BALANCE,
        "paper_mode": config.PAPER_MODE,
        "check_interval_s": config.CHECK_INTERVAL_S,
        # Strategy flags
        "latency_arb_enabled": config.LATENCY_ARB_ENABLED,
        "strike_mono_enabled": config.STRIKE_MONO_ENABLED,
        # Strike Monotonicity params
        "sm_min_violation_edge": config.SM_MIN_VIOLATION_EDGE,
        "sm_scan_interval_s": config.SM_SCAN_INTERVAL_S,
        "sm_max_position_pct": config.SM_MAX_POSITION_PCT,
        "sm_max_spread_width": config.SM_MAX_SPREAD_WIDTH,
    }


@app.post("/api/config")
def update_config(req: ConfigRequest, _auth=Depends(verify_token)):
    """Update trading parameters."""
    if req.edge_threshold is not None:
        config.EDGE_THRESHOLD = req.edge_threshold
    if req.max_position_pct is not None:
        config.MAX_POSITION_PCT = req.max_position_pct
    if req.daily_loss_limit is not None:
        config.DAILY_LOSS_LIMIT = req.daily_loss_limit
    if req.total_drawdown_kill is not None:
        config.TOTAL_DRAWDOWN_KILL = req.total_drawdown_kill
    if req.min_price_change_pct is not None:
        config.MIN_PRICE_CHANGE_PCT = req.min_price_change_pct
    if req.min_ask_depth_usdc is not None:
        config.MIN_ASK_DEPTH_USDC = req.min_ask_depth_usdc
    if req.kelly_cap is not None:
        config.KELLY_CAP = req.kelly_cap
    if req.sigmoid_k is not None:
        config.SIGMOID_K = req.sigmoid_k
    if req.sigmoid_scale is not None:
        config.SIGMOID_SCALE = req.sigmoid_scale
    if req.edge_confidence is not None:
        config.EDGE_CONFIDENCE = req.edge_confidence
    if req.initial_balance is not None:
        config.INITIAL_BALANCE = req.initial_balance
    # Strategy enable/disable
    if req.latency_arb_enabled is not None:
        config.LATENCY_ARB_ENABLED = req.latency_arb_enabled
    if req.strike_mono_enabled is not None:
        config.STRIKE_MONO_ENABLED = req.strike_mono_enabled
    # Strike Monotonicity params
    if req.sm_min_violation_edge is not None:
        config.SM_MIN_VIOLATION_EDGE = req.sm_min_violation_edge
    if req.sm_scan_interval_s is not None:
        config.SM_SCAN_INTERVAL_S = req.sm_scan_interval_s
    if req.sm_max_position_pct is not None:
        config.SM_MAX_POSITION_PCT = req.sm_max_position_pct
    if req.sm_max_spread_width is not None:
        config.SM_MAX_SPREAD_WIDTH = req.sm_max_spread_width
    return {"status": "updated", **get_config()}


@app.post("/api/start")
def api_start(req: StartRequest, _auth=Depends(verify_token)):
    """Start the bot engine."""
    if is_running():
        return {"status": "already_running"}
    try:
        if req.paper_balance and req.paper_mode:
            bot_state.reset(initial_balance=req.paper_balance)
        start_bot(paper_mode=req.paper_mode)
        mode = "paper" if req.paper_mode else "live"
        return {"status": "started", "mode": mode}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/api/stop")
def api_stop(_auth=Depends(verify_token)):
    """Stop the bot (auto-liquidates positions)."""
    stop_bot()
    return {"status": "stopped"}


@app.post("/api/reset")
def api_reset(req: ResetRequest, _auth=Depends(verify_token)):
    """Reset current mode state."""
    if is_running():
        return {"status": "error", "message": "Stop the bot before resetting"}
    bal = req.initial_balance or config.INITIAL_BALANCE
    bot_state.reset(initial_balance=bal)
    return {"status": "reset", "balance": bal}


@app.post("/api/liquidate")
def api_liquidate(_auth=Depends(verify_token)):
    """Emergency liquidate all positions."""
    from bot.engine import _engine as eng
    if eng is None:
        return {"status": "error", "message": "No engine"}
    if config.PAPER_MODE:
        import bot.paper_trader as _pt
        pt = eng._paper_trader
        count = pt.open_count
        orig = _pt._MAX_HOLD_S
        _pt._MAX_HOLD_S = 0
        pt.resolve_pending(bot_state.record_trade)
        _pt._MAX_HOLD_S = orig
        return {"status": "liquidated", "closed": count - pt.open_count}
    else:
        results = eng._live_trader.liquidate_all(bot_state.record_trade)
        eng._sync_live_balance()
        sold = sum(1 for r in results if r.get("status") in ("sold", "sold_untracked"))
        failed = sum(1 for r in results if r.get("status") == "sell_failed")
        return {"status": "liquidated", "sold": sold, "failed": failed}


@app.post("/api/preset/{name}")
def apply_preset(name: str, _auth=Depends(verify_token)):
    """Apply a trading preset."""
    presets = {
        "conservative": (0.05, 0.04, 0.10, 0.05),
        "moderate":     (0.03, 0.08, 0.20, 0.03),
        "aggressive":   (0.015, 0.12, 0.40, 0.01),
    }
    p = presets.get(name)
    if not p:
        return {"status": "error", "message": f"Unknown preset: {name}"}
    config.EDGE_THRESHOLD, config.MAX_POSITION_PCT, config.DAILY_LOSS_LIMIT, config.MIN_PRICE_CHANGE_PCT = p
    return {"status": "applied", "preset": name, **get_config()}


# ── Auth validation ───────────────────────────────────────────────────────────

@app.get("/api/auth/validate")
def validate_auth(_auth=Depends(verify_token)):
    """Validate the API key. Returns 200 if valid, 401 if not."""
    return {"status": "valid"}


# ── Credentials management ────────────────────────────────────────────────────

@app.get("/api/credentials/status")
def credentials_status():
    """Check if Polymarket credentials are configured."""
    return {"has_credentials": config.has_live_credentials()}


@app.post("/api/credentials")
def save_credentials(req: CredentialsRequest, _auth=Depends(verify_token)):
    """Store Polymarket private key in memory for this session.
    API credentials are derived automatically from the PK at connection time."""
    config.POLYMARKET_PK = config.sanitize_hex(req.polymarket_pk)
    valid = config.has_live_credentials()
    logger.info("Polymarket credentials %s", "configured" if valid else "cleared")
    return {"status": "saved", "has_credentials": valid}


# ── Application logs ──────────────────────────────────────────────────────────

@app.get("/api/logs")
def get_logs(limit: int = 200):
    """Return recent application log entries."""
    return {"entries": _mem_handler.get_entries(limit)}


# ── WebSocket ───────────────────────────────────────────────────────────────

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, token: str = Query(default="")):
    if config.API_SECRET and token != config.API_SECRET:
        await ws.close(code=1008, reason="Unauthorized")
        return
    await ws.accept()
    last_quant_seq = 0

    try:
        while True:
            s = bot_state.get()
            positions = _get_positions()

            await ws.send_json({
                "type": "tick",
                "data": {
                    **s.to_dict(),
                    "positions": positions,
                },
            })

            new_entries, last_quant_seq = bot_state.get_quant_log_since(last_quant_seq)
            if new_entries:
                await ws.send_json({
                    "type": "quant",
                    "entries": [asdict(e) for e in new_entries],
                })

            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.debug("WebSocket closed: %s", e)


# ── Helpers ─────────────────────────────────────────────────────────────────

def _get_positions() -> list:
    """Get open positions from the active trader."""
    from bot.engine import _engine as eng
    if eng is None:
        return []

    positions = []
    if config.PAPER_MODE:
        for t in list(eng._paper_trader._pending):
            positions.append({
                "trade_id": t.trade_id,
                "symbol": t.symbol,
                "direction": t.direction,
                "size_usdc": round(t.size_usdc, 2),
                "shares": round(t.size_usdc / max(t.entry_prob, 0.01), 2),
                "entry_prob": round(t.entry_prob, 4),
                "win_prob": round(t.win_prob, 4),
                "entered_at": t.entered_at,
                "held_s": round(time.time() - t.entered_at, 1),
                "market_id": getattr(t, "market_id", ""),
                "contract_name": getattr(t, "contract_name", ""),
                "strategy": getattr(t, "strategy", "latency_arb"),
                "status": "HOLDING",
            })
    else:
        for t in list(eng._live_trader._positions):
            buy_id = getattr(t, "buy_order_id", "")
            sell_id = getattr(t, "sell_order_id", "")
            if buy_id and not buy_id.startswith("filled:"):
                status = "BUYING"
            elif sell_id:
                status = "SELLING"
            else:
                status = "HOLDING"

            positions.append({
                "trade_id": t.trade_id,
                "symbol": t.symbol,
                "direction": t.direction,
                "size_usdc": round(t.size_usdc, 2),
                "shares": round(t.shares, 4),
                "entry_prob": round(t.entry_prob, 4),
                "win_prob": round(t.win_prob, 4),
                "entered_at": t.entered_at,
                "held_s": round(time.time() - t.entered_at, 1),
                "market_id": getattr(t, "market_id", ""),
                "contract_name": getattr(t, "contract_name", ""),
                "strategy": getattr(t, "strategy", "latency_arb"),
                "status": status,
            })

    return positions


def _parse_ts(ts_str: str) -> float:
    """Parse an ISO timestamp string to Unix epoch seconds."""
    try:
        return datetime.fromisoformat(ts_str).timestamp()
    except (ValueError, TypeError):
        return 0.0


# ── Static files (production: serve React build) ───────────────────────────

FRONTEND_DIST = Path(__file__).parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{path:path}")
    def serve_spa(path: str):
        """Serve React SPA — all non-API routes return index.html."""
        file_path = FRONTEND_DIST / path
        if file_path.exists() and file_path.is_file():
            return FileResponse(str(file_path))
        return FileResponse(str(FRONTEND_DIST / "index.html"))


# ── Entry point ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
