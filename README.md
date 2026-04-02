# NEXUS Trading Terminal

Latency-arbitrage bot for Polymarket BTC/ETH binary contracts. Detects when Binance price moves faster than Polymarket odds update, and trades the discrepancy.

Includes a React dashboard for real-time monitoring, position management, and parameter tuning.

## Quick Start

### Paper mode (no API keys needed)

```bash
# Backend
pip install -r requirements.txt
cd src && uvicorn api:app --host 0.0.0.0 --port 8000

# Frontend (separate terminal)
cd frontend && npm install && npm run dev
# Open http://localhost:5173
```

### Production (single server)

```bash
pip install -r requirements.txt
cd frontend && npm install && npm run build && cd ..
cd src && uvicorn api:app --host 0.0.0.0 --port 8000
# Open http://localhost:8000
```

### Live mode

```bash
cp .env.example .env
# Edit .env: set POLYMARKET_PK, API_KEY, SECRET, PASSPHRASE
# Edit .env: set PAPER_MODE=false
cd src && uvicorn api:app --host 0.0.0.0 --port 8000
```

Live mode requires a funded Polymarket wallet. See [Polymarket API docs](https://docs.polymarket.com) for credential setup.

## Configuration

All settings are loaded from environment variables (`.env` file). Copy `.env.example` to get started:

```bash
cp .env.example .env
```

### Trading parameters

| Variable | Default | Description |
|---|---|---|
| `PAPER_MODE` | `true` | Paper trading mode (no real funds) |
| `INITIAL_BALANCE` | `300` | Starting USDC balance for paper mode |
| `EDGE_THRESHOLD` | `0.03` | Minimum edge to enter a trade (0.03 = 3%) |
| `MAX_POSITION_PCT` | `0.08` | Max single position as % of portfolio |
| `MIN_PRICE_CHANGE_PCT` | `0.01` | Min 30s Binance price move to evaluate |
| `MIN_ASK_DEPTH_USDC` | `1000` | Min 24h market volume to trade |
| `KELLY_CAP` | `0.5` | Max raw Kelly fraction (halved internally) |

### Risk management

| Variable | Default | Description |
|---|---|---|
| `DAILY_LOSS_LIMIT` | `0.20` | Halt bot if daily loss exceeds this (0.20 = 20%) |
| `TOTAL_DRAWDOWN_KILL` | `0.40` | Kill switch: peak-to-trough drawdown limit |

### Infrastructure

| Variable | Default | Description |
|---|---|---|
| `POLYMARKET_HOST` | `https://clob.polymarket.com` | CLOB API endpoint |
| `GAMMA_PROXY_HOST` | `https://gamma-api.polymarket.com` | Gamma API (or your Cloudflare Worker proxy) |
| `POLYGON_RPC_URL` | `https://1rpc.io/matic` | Polygon RPC for on-chain approvals |

### Presets

The API provides three built-in parameter presets, selectable via `POST /api/preset/{name}`:

| Preset | Edge | Max Position | Daily Loss | Min Move |
|---|---|---|---|---|
| `conservative` | 5% | 4% | 10% | 5% |
| `moderate` | 3% | 8% | 20% | 3% |
| `aggressive` | 1.5% | 12% | 40% | 1% |

## Dashboard

The React frontend provides:

- **Data bar**: Real-time BTC/ETH prices, portfolio balance, PnL, win rate, drawdown
- **Portfolio chart**: Balance over time with timeframe filters (1h, 4h, 1d, 1w, all)
- **Positions table**: Open positions with status (BUYING/HOLDING/SELLING), hold time, contract names
- **Trades table**: Resolved trade history with PnL color coding
- **Quant log**: Every evaluation cycle showing price changes, implied probabilities, edges, and decisions
- **Risk meters**: Visual daily PnL and drawdown bars
- **Controls**: Start/stop, mode toggle, parameter sliders, presets, emergency liquidation

The frontend connects via WebSocket for real-time updates (1s interval) with automatic REST polling fallback.

## Running Tests

```bash
pip install -r requirements.txt
pytest tests/ -v
```

48 tests covering arbitrage edge detection, paper trading mechanics, Kelly sizing, and kill switches.

## Deployment (Render)

The included `render.yaml` deploys the full stack:

```bash
# Builds frontend, then serves FastAPI + static React build
buildCommand: pip install -r requirements.txt && cd frontend && npm ci && npm run build
startCommand: cd src && uvicorn api:app --host 0.0.0.0 --port $PORT
```

Set environment variables in the Render dashboard.

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for detailed design documentation.

```
src/
├── api.py                    # FastAPI REST + WebSocket API
├── config.py                 # Environment-based configuration
└── bot/
    ├── types.py              # Shared dataclasses (Trade, QuantLogEntry)
    ├── engine.py             # Main loop (ArbitrageEngine thread)
    ├── state.py              # Thread-safe state manager + persistence
    ├── binance_feed.py       # Binance WebSocket + 30s rolling PriceWindow
    ├── market_discovery.py   # Gamma/CLOB market finder + caching
    ├── pricing.py            # Entry/exit price computation + liquidity
    ├── order_client.py       # Live CLOB order execution
    ├── arbitrage.py          # Edge detection (sigmoid model)
    ├── risk_manager.py       # Kelly sizing + kill switches
    ├── paper_trader.py       # Paper trade simulation
    └── live_trader.py        # Live trade execution + position mgmt
frontend/                     # React + TypeScript (Vite)
```

## API Reference

See [docs/API.md](docs/API.md) for full endpoint documentation with request/response examples.

## Legal Notice

Polymarket is not available to US residents. Check legal status in your jurisdiction before using live mode. This software is for educational purposes.
