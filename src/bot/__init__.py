"""
Polymarket latency-arbitrage trading bot.

Modules:
    types            — shared dataclasses (Trade, QuantLogEntry)
    engine           — main bot loop (ArbitrageEngine thread)
    state            — thread-safe state manager + persistence
    binance_feed     — real-time Binance WebSocket price feed
    market_discovery — Polymarket market finder (Gamma API + CLOB fallback)
    pricing          — entry/exit price computation + liquidity checks
    order_client     — live CLOB order execution (PolymarketClient)
    arbitrage        — edge detection (sigmoid → implied probability)
    risk_manager     — Kelly sizing + kill switches
    paper_trader     — paper trade simulation
    live_trader      — live trade execution + position management
"""
