# Polymarket Arbitrage Bot

Latency-arbitrage bot for Polymarket BTC/ETH short-duration contracts, with a real-time management dashboard.

## How it works

The bot exploits the ~2.7s pricing lag between Binance and Polymarket:
1. Subscribes to Binance BTC/ETH WebSocket feeds (public, no auth)
2. Detects sharp price moves over a 30-second rolling window
3. Compares implied probability to Polymarket's current contract odds
4. When the edge exceeds the threshold (default 3%), sizes a position via Kelly Criterion
5. Executes the trade (paper simulation or live via Polymarket CLOB API)

## Quick Start

**Paper mode (no API keys needed):**
```bash
pip install -r requirements.txt
cd src && python app.py
# Open http://localhost:8050, click ▶ Start
```

**Live mode:**
```bash
cp .env.example .env
# Fill in POLYMARKET_PK, API_KEY, SECRET, PASSPHRASE
# Set PAPER_MODE=false
python src/app.py
```

## Configuration

Copy `.env.example` to `.env` and adjust:

| Variable | Default | Description |
|---|---|---|
| `PAPER_MODE` | `true` | Paper trading (no real funds) |
| `INITIAL_BALANCE` | `300` | Starting USDC balance |
| `EDGE_THRESHOLD` | `0.03` | Min edge % to enter a trade |
| `MAX_POSITION_PCT` | `0.08` | Max position as % of balance |
| `DAILY_LOSS_LIMIT` | `0.20` | Daily loss halt at -20% |
| `TOTAL_DRAWDOWN_KILL` | `0.40` | Total drawdown kill switch at -40% |

## Running Tests

```bash
pip install -r requirements.txt
pytest tests/ -v
```

## Dashboard

The management GUI shows:
- Real-time BTC/ETH prices from Binance
- Portfolio balance, PnL, win rate, drawdown
- PnL growth chart
- Recent trades table (color-coded win/loss)
- Risk meters (daily PnL, drawdown bars)
- Start/Stop controls and config sliders

## Risk Management

- **Kelly Criterion**: positions sized at half-Kelly (conservative)
- **Max position**: never exceeds 8% of portfolio per trade
- **Daily loss limit**: bot halts if daily drawdown exceeds 20%
- **Kill switch**: bot halts if total drawdown exceeds 40%

## Legal Notice

Polymarket is not available to US residents. Check legal status in your jurisdiction before using live mode. This software is for educational purposes.
