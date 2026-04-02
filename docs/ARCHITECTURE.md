# Architecture

## Overview

NEXUS is a latency-arbitrage trading system that exploits the price update delay between Binance (millisecond updates) and Polymarket (1-60 second updates). It consists of a Python backend running the trading engine and a React frontend providing real-time monitoring.

```
                    ┌─────────────────────────────┐
                    │     React Frontend (Vite)    │
                    │   WS + REST polling fallback │
                    └──────────┬──────────────────┘
                               │
                    ┌──────────▼──────────────────┐
                    │     FastAPI (api.py)          │
                    │   REST endpoints + WS /ws     │
                    │   Serves static build in prod │
                    └──────────┬──────────────────┘
                               │
                    ┌──────────▼──────────────────┐
                    │   ArbitrageEngine (thread)    │
                    │   engine.py — main loop        │
                    └──┬───────┬──────────┬────────┘
                       │       │          │
            ┌──────────▼┐  ┌──▼────────┐ ┌▼───────────────┐
            │ Binance WS │  │ Polymarket│ │ Trade Execution │
            │ Price Feed │  │ Markets + │ │ Paper / Live    │
            │            │  │ Pricing   │ │                 │
            └────────────┘  └───────────┘ └─────────────────┘
```

## Module Responsibilities

### Entry point: `api.py`

FastAPI application providing REST + WebSocket API. Serves the React frontend in production. Does not contain business logic — delegates to `engine.py` and `state.py`.

Key design decision: the API directly accesses the engine's internal `_paper_trader` and `_live_trader` for position data and emergency liquidation. This is intentional — the API is the only consumer and the engine is a singleton.

### `bot/engine.py` — ArbitrageEngine

The core orchestrator. Runs as a daemon thread with an internal asyncio event loop.

**Loop cycle** (every `CHECK_INTERVAL_S` = 0.5s):

1. Check kill switches (daily loss, total drawdown)
2. For each symbol (BTC, ETH):
   - Skip if price change below `MIN_PRICE_CHANGE_PCT`
   - Fetch market and midpoints
   - Calculate edge for both UP and DOWN
   - Apply filters: throttle, open position, liquidity
   - If edge > threshold: size via Kelly, execute trade
3. Resolve pending positions (check holds, place exits)
4. Sync live balance (every 30s in live mode)

**Thread safety:** The engine runs in its own thread. All state mutations go through `StateManager` which uses a threading lock. Price updates from the Binance WebSocket callback are also guarded.

**Failure handling:** Consecutive API failures trigger exponential backoff (5s, 10s, 20s... max 60s) to prevent request spam against Polymarket.

### `bot/state.py` — StateManager

Thread-safe singleton managing separate `BotState` instances for paper and live modes.

**Dual-state architecture:** Paper and live modes maintain independent balances, trades, and PnL histories. Switching modes swaps the active state pointer. Prices are shared across both states (Binance feed is mode-independent).

**Persistence:** State is serialized to `data/trades_paper.json` and `data/trades_live.json` after each trade. The last 500 trades and 500 PnL history points are retained. On startup, legacy `data/trades.json` is migrated to the live file if the new files don't exist.

### `bot/types.py` — Shared dataclasses

Contains `Trade` and `QuantLogEntry` — extracted to break circular import dependencies between `state.py`, `paper_trader.py`, and `live_trader.py`.

### `bot/binance_feed.py` — BinanceFeed

Async WebSocket consumer for Binance `btcusdt@trade` and `ethusdt@trade` streams.

**PriceWindow:** A time-bounded deque that maintains the last 30 seconds of trades and exposes the percentage price change. This is the raw signal that drives the arbitrage model.

**Reconnection:** Exponential backoff from 1s to 60s on disconnect. The feed is started as an asyncio task inside the engine's event loop.

### `bot/market_discovery.py` — Market finder

Discovers active BTC/ETH price-direction markets from two sources:

1. **Gamma API** (primary): Queries `/events` sorted by 24h volume, filters by asset regex and directional keywords, maps YES/NO to UP/DOWN
2. **CLOB `/sampling-markets`** (fallback): Used when Gamma is unreachable

Markets are sorted by near-term first (expiry < 7 days), then ATM proximity (closest to 0.50). Cached for 5 minutes.

**Design decision:** The bot targets ATM contracts because they have maximum delta (sensitivity to the underlying). A contract at 0.95 barely moves on a 0.5% BTC change.

### `bot/pricing.py` — Price computation

Two deliberately separate pricing paths:

**Entry pricing** (`get_midpoints`):
1. CLOB `/book` midpoint (real-time, requires spread < 20%)
2. Gamma API `outcomePrices` (15s cache)
3. Last known midpoint (stale fallback)
4. 0.50 neutral (absolute fallback)

**Exit pricing** (`get_exit_mid`):
1. CLOB `/book` best bid (always fresh, no cache)
2. Last known mid from prior entry-side fetches
3. Stale market cache (last resort)

Gamma API is **intentionally excluded** from exit pricing. Its ~60s batch updates caused artificial PnL spikes: entry sees stale price, Gamma updates, exit sees the jump as profit. Using only the CLOB book for exits gives realistic price data.

**Liquidity gate** (`check_entry_liquidity`): Gates on 24h volume rather than CLOB spread. Polymarket's BTC/ETH markets trade primarily via the Gamma AMM, so the CLOB orderbook often shows phantom orders at 0.01/0.99 (spread = 0.98) even when the market is actively trading thousands per day. The spread is meaningless as a liquidity signal.

### `bot/order_client.py` — PolymarketClient

Wraps `py-clob-client` for live order execution. In paper mode, all methods are no-ops.

**On initialization (live mode):**
1. Creates authenticated CLOB client
2. Ensures ERC-1155 `setApprovalForAll` on the Polymarket CTF contract for three spender addresses (Exchange, NegRisk Exchange, NegRisk Adapter). Tries multiple Polygon RPCs.

**Market sell strategy** (for liquidation):
1. FOK (fill-or-kill)
2. FAK (fill-and-kill)
3. Aggressive limit at mid - 0.03

### `bot/arbitrage.py` — Edge detection

Pure functions. No state, no I/O.

**Implied probability model:** Logistic sigmoid with `k=4.0`, normalized so a 2% move maps to ~1 unit. This gives:
- 0% move: 50% probability
- 0.5% move: ~73% probability
- 2% move: ~98% probability

**Edge:** `implied_probability(price_change) - market_midpoint`. Positive = contract is underpriced for that direction.

### `bot/risk_manager.py` — Kelly + kill switches

**Position sizing:** Full Kelly (`f* = (b*p - q) / b`), halved for safety, capped at `MAX_POSITION_PCT`.

**Kill switches:**
- **Daily loss halt:** Triggers when `daily_pnl_pct <= -DAILY_LOSS_LIMIT`. Resets at UTC midnight.
- **Total drawdown kill:** Triggers when `drawdown >= TOTAL_DRAWDOWN_KILL`. Requires manual restart.

### `bot/paper_trader.py` — Paper simulation

Models realistic latency-arbitrage execution:

1. Entry at Polymarket mid + random slippage (0-0.7%)
2. Hold for minimum 60s (simulates Polymarket catch-up time)
3. Exit at current CLOB bid after hold period
4. Force-exit at 600s (max hold) to free capital
5. PnL = `size_usdc * (exit_mid / entry_prob - 1)`

This mirrors live trading where you buy underpriced contracts and sell once the market adjusts.

### `bot/live_trader.py` — Live execution

Manages real positions through the full lifecycle:

1. **Entry:** Limit buy at mid + 0.01 (cross the spread for fill)
2. **Fill confirmation:** Poll order status. Cancel after 120s if unfilled.
3. **Share sync:** Check on-chain balance after fill (fees reduce actual shares)
4. **Exit:** After 60s hold, place limit sell at current bid. Reprice every 30s. Apply aggressive discount as time pressure increases.
5. **Force close:** At 600s, cancel sell order and record at last known price.
6. **Liquidation:** Cancel all orders, sell each position (FOK/FAK/limit), then scan wallet for untracked tokens.
7. **Recovery:** On startup, queries CLOB trade history and on-chain balances to rebuild position list.

## Data Flow

```
Binance WebSocket
    │
    ▼
PriceWindow (30s deque)
    │
    ├──▶ BotState (btc_price, btc_change_30s)  ──▶ API /ws tick
    │
    ▼
Engine._check_and_trade()
    │
    ├──▶ get_best_market(symbol)           [market_discovery.py]
    ├──▶ get_midpoints(symbol)             [pricing.py]
    ├──▶ implied_probability(change, dir)  [arbitrage.py]
    ├──▶ calculate_edge(change, mid, dir)  [arbitrage.py]
    ├──▶ find_best_opportunity(...)        [arbitrage.py]
    ├──▶ check_entry_liquidity(...)        [pricing.py]
    ├──▶ position_size_usdc(...)           [risk_manager.py]
    │
    ▼
PaperTrader.enter_trade() / LiveTrader.enter_trade()
    │
    ▼
BotState.record_trade() ──▶ JSON persistence ──▶ API /ws tick
```

## Key Design Decisions

### Why a background thread instead of async-only?

The engine runs in a thread with its own asyncio loop rather than sharing the FastAPI event loop. This decouples the trading loop from HTTP request handling. A slow API response or WebSocket flood cannot delay trade execution.

### Why separate paper and live state?

Users switch between modes frequently during testing. Separate state prevents a paper-mode reset from wiping live trade history, and vice versa. The mode pointer swap is atomic.

### Why not use Polymarket's real-time WebSocket?

Polymarket's CLOB WebSocket provides order-level data, but it's complex and requires authentication. For this use case, polling the `/book` endpoint every 15s for entry pricing and on-demand for exit pricing provides sufficient freshness. The arbitrage edge exists on a 1-60s timescale — the CLOB poll latency is negligible compared to the Gamma API lag.

### Why half-Kelly instead of full Kelly?

Full Kelly maximizes long-run growth rate but has extreme variance (50% drawdowns are mathematically expected). Half-Kelly sacrifices ~25% of expected growth for ~50% variance reduction. For a trading bot where drawdown triggers a kill switch, the lower variance of half-Kelly extends runtime.

### Why the Cloudflare Worker proxy?

The Gamma API (`gamma-api.polymarket.com`) may block certain IP ranges or rate-limit aggressive polling. The included `gamma_relay_worker.js` deploys to Cloudflare Workers as a transparent proxy that whitelists only `/events` and `/markets/*` GET requests. It adds no authentication or transformation — just IP rotation.
