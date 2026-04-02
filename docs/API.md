# API Reference

Base URL: `http://localhost:8000`

The NEXUS Trading Terminal exposes a REST API and a WebSocket endpoint. All REST endpoints return JSON. No authentication is required (the API is designed for local or single-tenant use).

## REST Endpoints

### GET /api/state

Full bot state snapshot including open positions.

**Response:**

```json
{
  "status": "paper",
  "halt_reason": "",
  "started_at": "2026-04-02T14:30:00+00:00",
  "balance": 305.42,
  "initial_balance": 300.00,
  "peak_balance": 310.00,
  "total_pnl": 5.42,
  "total_pnl_pct": 1.81,
  "win_rate": 66.7,
  "total_trades": 6,
  "wins": 4,
  "losses": 2,
  "drawdown": 1.48,
  "daily_pnl": 3.20,
  "daily_pnl_pct": 1.06,
  "btc_price": 84250.50,
  "btc_change": 0.032,
  "eth_price": 1870.25,
  "eth_change": -0.015,
  "positions": [
    {
      "trade_id": 7,
      "symbol": "BTC",
      "direction": "UP",
      "size_usdc": 12.50,
      "shares": 22.73,
      "entry_prob": 0.5500,
      "win_prob": 0.6800,
      "entered_at": 1712067000.5,
      "held_s": 45.2,
      "market_id": "0x1234...",
      "contract_name": "Will Bitcoin be above $84,000 on April 2?",
      "status": "HOLDING"
    }
  ]
}
```

**State fields:**

| Field | Type | Description |
|---|---|---|
| `status` | string | `stopped`, `paper`, `live`, or `halted` |
| `halt_reason` | string | Empty unless halted. Human-readable halt message |
| `balance` | float | Current portfolio balance (USDC) |
| `total_pnl` | float | Total profit/loss since start |
| `total_pnl_pct` | float | Total PnL as percentage |
| `win_rate` | float | Win percentage (0-100) |
| `drawdown` | float | Current peak-to-trough drawdown as percentage |
| `daily_pnl` | float | Today's PnL (USDC) |
| `daily_pnl_pct` | float | Today's PnL as percentage |
| `btc_price` | float | Current BTC/USDT price from Binance |
| `btc_change` | float | BTC 30-second price change (percentage points) |
| `positions` | array | Currently open positions (see Position schema below) |

**Position status values:**

| Status | Meaning |
|---|---|
| `BUYING` | Buy order placed, not yet filled (live mode only) |
| `HOLDING` | Position is open and being held |
| `SELLING` | Sell order placed, awaiting fill (live mode only) |

---

### GET /api/trades

Resolved trade history (most recent first, max 500).

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `win` | bool | Filter by win/loss. Omit for all trades |

**Example:** `GET /api/trades?win=true`

**Response:**

```json
{
  "trades": [
    {
      "id": 6,
      "timestamp": "2026-04-02T14:25:00+00:00",
      "symbol": "BTC",
      "direction": "UP",
      "size_usdc": 10.00,
      "entry_prob": 0.5200,
      "exit_prob": 0.5650,
      "pnl": 0.8654,
      "win": true,
      "resolved": true,
      "market_id": "0x1234...",
      "contract_name": "Will Bitcoin be above $84,000 on April 2?"
    }
  ]
}
```

---

### GET /api/quant-log

Last 100 engine evaluation cycles, showing the full decision pipeline for each market check.

**Response:**

```json
{
  "entries": [
    {
      "timestamp": "14:30:05",
      "symbol": "BTC",
      "price_change_pct": 0.0320,
      "up_mid": 0.5200,
      "down_mid": 0.4800,
      "implied_up": 0.5639,
      "implied_down": 0.4361,
      "edge_up": 0.0439,
      "edge_down": -0.0439,
      "decision": "TRADE",
      "reason": "",
      "direction": "UP",
      "size_usdc": 12.50,
      "kelly_frac": 0.1200,
      "half_kelly": 0.0600
    }
  ]
}
```

**Decision values:** `TRADE` (opportunity found and executed) or `SKIP` (with reason).

**Common skip reasons:**

| Reason | Meaning |
|---|---|
| `throttle` | Same-symbol trade placed < 30s ago |
| `open position` | Already holding this symbol/direction |
| `below X% threshold` | Edge exists but under `EDGE_THRESHOLD` |
| `size $X < $1 min` | Kelly-sized position too small to trade |
| `illiquid (...)` | Market doesn't meet liquidity requirements |

---

### GET /api/pnl-history

Balance history for charting.

**Query parameters:**

| Param | Type | Default | Description |
|---|---|---|---|
| `timeframe` | string | `all` | Filter: `1h`, `4h`, `1d`, `1w`, or `all` |

**Response:**

```json
{
  "history": [
    { "ts": "2026-04-02T14:00:00+00:00", "balance": 300.00 },
    { "ts": "2026-04-02T14:25:00+00:00", "balance": 305.42 }
  ],
  "initial_balance": 300.00
}
```

---

### GET /api/config

Current trading parameters.

**Response:**

```json
{
  "edge_threshold": 0.03,
  "max_position_pct": 0.08,
  "daily_loss_limit": 0.20,
  "total_drawdown_kill": 0.40,
  "min_price_change_pct": 0.01,
  "min_ask_depth_usdc": 1000.0,
  "paper_mode": true,
  "initial_balance": 300.0,
  "check_interval_s": 0.5
}
```

---

### POST /api/config

Update trading parameters at runtime. Only include fields you want to change.

**Request body:**

```json
{
  "edge_threshold": 0.05,
  "max_position_pct": 0.04
}
```

**Response:** `{"status": "updated", ...full config...}`

---

### POST /api/start

Start the bot engine.

**Request body:**

```json
{
  "paper_mode": true,
  "paper_balance": 500.0
}
```

| Field | Type | Default | Description |
|---|---|---|---|
| `paper_mode` | bool | `true` | `true` for paper trading, `false` for live |
| `paper_balance` | float | null | Override starting balance (paper mode only) |

**Responses:**

| Status | Meaning |
|---|---|
| `{"status": "started", "mode": "paper"}` | Bot started successfully |
| `{"status": "already_running"}` | Bot was already running |
| `{"status": "error", "message": "..."}` | Failed (e.g., missing live credentials) |

---

### POST /api/stop

Stop the bot. Auto-liquidates all open positions before stopping.

**Response:** `{"status": "stopped"}`

---

### POST /api/reset

Reset the active mode's state (balance, trades, PnL). Bot must be stopped first.

**Request body:**

```json
{
  "initial_balance": 1000.0
}
```

**Responses:**

| Status | Meaning |
|---|---|
| `{"status": "reset", "balance": 1000.0}` | State reset successfully |
| `{"status": "error", "message": "Stop the bot before resetting"}` | Bot is still running |

---

### POST /api/liquidate

Emergency liquidation. Closes all open positions immediately.

**Paper mode response:**

```json
{"status": "liquidated", "closed": 2}
```

**Live mode response:**

```json
{"status": "liquidated", "sold": 2, "failed": 0}
```

Live mode additionally scans the wallet for untracked tokens and attempts to sell those too.

---

### POST /api/preset/{name}

Apply a predefined parameter set.

**Valid names:** `conservative`, `moderate`, `aggressive`

**Example:** `POST /api/preset/conservative`

**Response:** `{"status": "applied", "preset": "conservative", ...full config...}`

**Error:** `{"status": "error", "message": "Unknown preset: xyz"}`

---

## WebSocket

### WS /ws

Real-time state stream. Pushes two message types at ~1s intervals.

**Connection:**

```javascript
const ws = new WebSocket('ws://localhost:8000/ws')
```

**Tick message** (sent every second):

```json
{
  "type": "tick",
  "data": {
    "status": "paper",
    "balance": 305.42,
    "positions": [...],
    ...
  }
}
```

The `data` object has the same shape as `GET /api/state`.

**Quant log message** (sent when new entries are available):

```json
{
  "type": "quant",
  "entries": [
    {
      "timestamp": "14:30:05",
      "symbol": "BTC",
      "decision": "TRADE",
      ...
    }
  ]
}
```

Only new entries since the last push are sent (incremental updates).

**Reconnection:** The WebSocket does not send pings. Clients should implement reconnection with backoff. The React frontend reconnects after 5s and falls back to REST polling at 2s intervals while disconnected.

---

## Static Files

In production (when `frontend/dist/` exists), the API serves the React SPA:

- `/assets/*` serves static files from the Vite build
- All other non-`/api/*` paths return `index.html` (SPA routing)

In development, run the React dev server separately (`npm run dev` on port 5173).
