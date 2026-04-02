"""
Live trading executor for Polymarket CLOB.

Mirrors PaperTrader's interface but places real orders:
  - enter_trade()     → limit buy at current ask
  - resolve_pending() → poll order status; when entry fills, place limit sell
  - Position exits at current bid after _MIN_HOLD_S, with retry logic
  - recover_positions() → restore positions from on-chain state after restart
  - liquidate_all()     → emergency close all positions at market price
"""
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional

from bot.types import Trade

logger = logging.getLogger(__name__)

# Seconds to hold before attempting to exit (let market adjust to Binance move)
_MIN_HOLD_S = 60
# Seconds after which we re-price the sell order if it hasn't filled
_REPRICE_INTERVAL_S = 30
# Seconds after which we abandon exit attempts and record at last known price
_MAX_HOLD_S = 600
# How far below current bid to place aggressive sell when nearing max hold
_AGGRESSIVE_DISCOUNT = 0.02
# Polymarket CLOB minimum order size (shares)
_MIN_ORDER_SHARES = 5.0


@dataclass
class LivePosition:
    trade_id: int
    symbol: str
    direction: str       # UP or DOWN
    token_id: str        # CLOB token we hold
    shares: float        # number of binary shares (size_usdc / entry_prob)
    size_usdc: float     # USDC committed
    entry_prob: float    # price paid per share
    win_prob: float
    entered_at: float    # unix timestamp of buy fill
    market_id: str = ""
    contract_name: str = ""
    strategy: str = "latency_arb"

    # Order tracking
    buy_order_id: str = ""
    sell_order_id: str = ""
    sell_last_placed_at: float = 0.0
    sell_price: float = 0.0        # price of the current open sell order
    _shares_synced: bool = False    # True once actual on-chain balance has been checked


class LiveTrader:
    """
    Manages real open positions on the Polymarket CLOB.
    The engine calls:
        - enter_trade(...)        when an opportunity is found
        - resolve_pending(...)    on each tick to manage exits
    Thread-safe: all _positions mutations are guarded by _lock.
    """

    def __init__(self, client):
        """
        Args:
            client: initialized PolymarketClient (live mode)
        """
        self._client = client
        self._positions: List[LivePosition] = []
        self._lock = threading.Lock()

    # ── Entry ─────────────────────────────────────────────────────────────────

    def enter_trade(
        self,
        trade_id: int,
        symbol: str,
        direction: str,
        size_usdc: float,
        market_mid: float,
        win_prob: float,
        token_id: str,
        market_id: str = "",
        contract_name: str = "",
        strategy: str = "latency_arb",
    ) -> Optional[LivePosition]:
        """
        Place a limit buy order at the current ask (aggressive fill).
        Entry price = mid + half-spread, giving a realistic fill price.
        """
        # Buy slightly above mid to get filled (cross the spread)
        entry_price = min(market_mid + 0.01, 0.99)
        shares = round(size_usdc / entry_price, 4)

        # Ensure we buy enough shares to be sellable after fees (~2% fee reduction)
        min_buy_shares = round(_MIN_ORDER_SHARES / 0.97, 4)  # ~5.16 shares
        if shares < min_buy_shares:
            shares = min_buy_shares
            size_usdc = round(shares * entry_price, 4)
            logger.info("[%s] Size bumped to %.4f shares (%.2f USDC) to meet minimum order size",
                        symbol, shares, size_usdc)

        order_id = self._client.place_buy_order(
            token_id=token_id,
            shares=shares,
            price=entry_price,
        )
        if order_id is None:
            logger.error("[%s] Buy order placement failed", symbol)
            return None

        position = LivePosition(
            trade_id=trade_id,
            symbol=symbol,
            direction=direction,
            token_id=token_id,
            shares=shares,
            size_usdc=size_usdc,
            entry_prob=entry_price,
            win_prob=win_prob,
            entered_at=time.time(),
            market_id=market_id,
            contract_name=contract_name,
            strategy=strategy,
            buy_order_id=order_id,
        )
        with self._lock:
            self._positions.append(position)
        logger.info(
            "Live buy placed: %s %s size=%.2f shares=%.4f price=%.3f order=%s",
            symbol, direction, size_usdc, shares, entry_price, order_id,
        )
        return position

    # ── Position recovery ────────────────────────────────────────────────────

    def recover_positions(self, client):
        """
        On startup, query the CLOB for recent BUY fills and check which tokens
        we still hold on-chain.  Rebuild _positions so the dashboard and exit
        logic can manage them.
        """
        if client._live_client is None:
            return

        from py_clob_client.clob_types import AssetType, BalanceAllowanceParams
        from collections import defaultdict

        try:
            raw = client._live_client.get_trades()
            trade_list = raw if isinstance(raw, list) else raw.get("data", [])
        except Exception as e:
            logger.warning("recover_positions: get_trades failed: %s", e)
            return

        # Group BUY fills by token_id, compute average entry price
        token_buys: Dict[str, dict] = {}
        for t in trade_list:
            if t.get("status") != "CONFIRMED" or t.get("side") != "BUY":
                continue
            tok = t.get("asset_id", "")
            size = float(t.get("size", 0))
            price = float(t.get("price", 0))
            if tok not in token_buys:
                token_buys[tok] = {"total_shares": 0.0, "total_cost": 0.0}
            token_buys[tok]["total_shares"] += size
            token_buys[tok]["total_cost"] += size * price

        recovered = 0
        for token_id, info in token_buys.items():
            # Check on-chain balance — do we still hold these tokens?
            try:
                bal_resp = client._live_client.get_balance_allowance(
                    params=BalanceAllowanceParams(
                        asset_type=AssetType.CONDITIONAL, token_id=token_id
                    )
                )
                balance_raw = float(bal_resp.get("balance", "0"))
                balance = balance_raw / 1e6
            except Exception as e:
                logger.debug("recover: balance check failed for %s: %s", token_id[:15], e)
                continue

            if balance < 0.01:
                continue  # already sold or resolved

            avg_price = info["total_cost"] / max(info["total_shares"], 0.0001)

            # Try to resolve symbol/direction from the trade metadata
            symbol = "?"
            direction = "?"
            contract_name = f"recovered-{token_id[:12]}"
            market_id = ""
            for t in trade_list:
                if t.get("asset_id") == token_id and t.get("side") == "BUY":
                    # Try to get market info from the trade
                    mid = t.get("market", "")
                    if mid:
                        market_id = mid
                    break

            # Infer symbol from market question if available
            try:
                mkt = client._live_client.get_market(market_id) if market_id else None
                if mkt:
                    q = mkt.get("question", "")
                    contract_name = q or contract_name
                    qu = q.upper()
                    if "BTC" in qu or "BITCOIN" in qu:
                        symbol = "BTC"
                    elif "ETH" in qu or "ETHEREUM" in qu:
                        symbol = "ETH"
                    # Infer direction from token position (first token = YES)
                    tokens = mkt.get("tokens", [])
                    for i, tok in enumerate(tokens):
                        if str(tok.get("token_id", "")) == token_id:
                            outcome = tok.get("outcome", "").upper()
                            if outcome in ("YES", "UP"):
                                direction = "UP"
                            elif outcome in ("NO", "DOWN"):
                                direction = "DOWN"
                            else:
                                direction = "YES" if i == 0 else "NO"
                            break
            except Exception as e:
                logger.warning(
                    "recover_positions: get_market failed for market_id=%r token=%s: %s",
                    market_id, token_id[:15], e,
                )

            from bot.state import bot_state
            pos = LivePosition(
                trade_id=bot_state.next_trade_id(),
                symbol=symbol,
                direction=direction,
                token_id=token_id,
                shares=round(balance, 4),
                size_usdc=round(balance * avg_price, 4),
                entry_prob=round(avg_price, 4),
                win_prob=0.5,
                entered_at=time.time(),
                market_id=market_id,
                contract_name=contract_name,
                buy_order_id="filled:recovered",
            )
            with self._lock:
                # Avoid duplicating if already tracked
                existing_tokens = {p.token_id for p in self._positions}
                if token_id not in existing_tokens:
                    self._positions.append(pos)
                    recovered += 1

        if recovered:
            logger.info("Recovered %d open position(s) from wallet", recovered)

    # ── Exit management ───────────────────────────────────────────────────────

    def resolve_pending(
        self,
        record_trade_fn,
    ):
        """
        For each open position:
          - Confirm buy order filled (if not, skip until filled or timed out)
          - After _MIN_HOLD_S, place a limit sell at current bid
          - Re-price sell every _REPRICE_INTERVAL_S if unfilled
          - At _MAX_HOLD_S, record at last known price and release the position
        """
        from bot.pricing import get_exit_mid

        now = time.time()
        still_open = []

        with self._lock:
            snapshot = list(self._positions)

        for pos in snapshot:
            hold_s = now - pos.entered_at

            # ── 1. Check if buy order is filled ──────────────────────────────
            if not pos.buy_order_id.startswith("filled:"):
                status = self._client.get_order_status(pos.buy_order_id)
                if status == "MATCHED":
                    pos.buy_order_id = f"filled:{pos.buy_order_id}"
                    logger.info("[%s] Buy filled: %s", pos.symbol, pos.buy_order_id)
                elif status == "CANCELED":
                    logger.warning("[%s] Buy order canceled — dropping position", pos.symbol)
                    continue  # drop without recording
                elif hold_s > 120:
                    # Buy hasn't filled in 2 minutes — cancel and drop
                    self._client.cancel_order(pos.buy_order_id)
                    logger.warning("[%s] Buy unfilled after 120s — canceled", pos.symbol)
                    continue
                else:
                    still_open.append(pos)
                    continue

            # Buy confirmed filled — sync actual share count (fees reduce balance)
            # Only adjust if actual > 0 (avoids zeroing out on settlement delay)
            if not pos._shares_synced:
                actual = self._get_token_balance(pos.token_id)
                if actual is not None and 0.01 < actual < pos.shares:
                    logger.info("[%s] Shares adjusted for fees: %.4f → %.4f",
                                pos.symbol, pos.shares, actual)
                    pos.shares = actual
                    pos.size_usdc = round(actual * pos.entry_prob, 4)
                if actual is not None and actual > 0.01:
                    pos._shares_synced = True

            filled_hold_s = now - pos.entered_at

            # ── 2. Force-close at max hold ────────────────────────────────────
            if hold_s >= _MAX_HOLD_S:
                if pos.sell_order_id:
                    self._client.cancel_order(pos.sell_order_id)
                exit_price = get_exit_mid(pos.symbol, pos.direction) or pos.entry_prob
                self._record(pos, exit_price, record_trade_fn, reason="max_hold")
                continue

            # ── 3. Wait minimum hold before exiting ──────────────────────────
            if filled_hold_s < _MIN_HOLD_S:
                still_open.append(pos)
                continue

            # ── 4. Check if existing sell order filled ────────────────────────
            if pos.sell_order_id:
                status = self._client.get_order_status(pos.sell_order_id)
                if status == "MATCHED":
                    self._record(pos, pos.sell_price, record_trade_fn, reason="sell_filled")
                    continue
                elif status == "CANCELED":
                    pos.sell_order_id = ""  # will re-place below
                elif now - pos.sell_last_placed_at < _REPRICE_INTERVAL_S:
                    still_open.append(pos)
                    continue
                else:
                    # Still open and time to reprice — cancel first
                    self._client.cancel_order(pos.sell_order_id)
                    pos.sell_order_id = ""

            # ── 5. Cooldown check for failed sell placements ────────────────
            if not pos.sell_order_id and pos.sell_last_placed_at:
                if now - pos.sell_last_placed_at < _REPRICE_INTERVAL_S:
                    still_open.append(pos)
                    continue

            # ── 6. Place (or re-place) sell order ────────────────────────────
            exit_price = get_exit_mid(pos.symbol, pos.direction)
            if exit_price is None:
                still_open.append(pos)
                continue

            # Aggressive discount when nearing max hold
            time_pressure = (hold_s - _MIN_HOLD_S) / (_MAX_HOLD_S - _MIN_HOLD_S)
            discount = _AGGRESSIVE_DISCOUNT * time_pressure
            sell_price = max(0.01, exit_price - discount)

            # Re-check actual balance before selling (fees, partial fills)
            actual = self._get_token_balance(pos.token_id)
            sell_shares = pos.shares
            if actual is not None and actual > 0.01:
                sell_shares = min(pos.shares, actual)
            elif actual is not None and actual <= 0.01:
                logger.warning("[%s] Token balance is 0 — position already resolved?", pos.symbol)
                self._record(pos, sell_price, record_trade_fn, reason="balance_zero")
                continue

            if sell_shares < 0.01:
                still_open.append(pos)
                continue

            # Below Polymarket minimum order size — cannot place sell order
            if sell_shares < _MIN_ORDER_SHARES:
                logger.warning(
                    "[%s] Shares %.4f below minimum order size (%.0f) — closing at market price",
                    pos.symbol, sell_shares, _MIN_ORDER_SHARES,
                )
                self._record(pos, sell_price, record_trade_fn, reason="below_min_size")
                continue

            sell_id = self._client.place_sell_order(
                token_id=pos.token_id,
                shares=sell_shares,
                price=sell_price,
            )
            if sell_id:
                pos.sell_order_id = sell_id
                pos.sell_price = sell_price
                pos.sell_last_placed_at = now
                logger.info(
                    "[%s] Sell placed: shares=%.4f price=%.3f order=%s (held=%ds)",
                    pos.symbol, pos.shares, sell_price, sell_id, int(hold_s),
                )
            else:
                # Sell placement failed — cooldown prevents retry spam
                pos.sell_last_placed_at = now
            still_open.append(pos)

        with self._lock:
            self._positions = still_open

    # ── Liquidation ──────────────────────────────────────────────────────────

    def liquidate_all(self, record_trade_fn) -> List[dict]:
        """
        Emergency-close all open positions at market price.
        1. Cancel all open orders.
        2. Sell each tracked position (FOK → FAK → limit).
        3. Wallet scan: sell any untracked tokens that still have on-chain balance.
        Only removes positions from tracking when the sell actually succeeds.
        """
        self._client.cancel_all_orders()

        # ── Phase 1: sell tracked positions ──
        with self._lock:
            to_close = list(self._positions)

        results = []
        sold_positions = []

        for pos in to_close:
            if not pos.buy_order_id.startswith("filled:"):
                self._client.cancel_order(pos.buy_order_id)
                sold_positions.append(pos)
                results.append({"token": pos.token_id[:12], "status": "buy_canceled"})
                continue

            # Check actual balance before selling
            actual = self._get_token_balance(pos.token_id)
            sell_shares = actual if (actual and actual > 0.01) else pos.shares

            # Below minimum order size — record as loss, can't sell on CLOB
            if sell_shares < _MIN_ORDER_SHARES:
                from bot.pricing import get_exit_mid
                exit_price = get_exit_mid(pos.symbol, pos.direction) or pos.entry_prob
                self._record(pos, exit_price, record_trade_fn, reason="below_min_size")
                sold_positions.append(pos)
                results.append({
                    "token": pos.token_id[:12], "status": "below_min_size",
                    "shares": sell_shares,
                })
                continue

            filled, price, oid = self._client.market_sell(pos.token_id, sell_shares)
            if filled:
                self._record(pos, price, record_trade_fn, reason="liquidated")
                sold_positions.append(pos)
                results.append({
                    "token": pos.token_id[:12], "status": "sold",
                    "price": round(price, 4), "shares": sell_shares,
                })
            else:
                # Keep in _positions so next liquidation attempt can retry
                results.append({"token": pos.token_id[:12], "status": "sell_failed"})

        # Only remove successfully sold/canceled positions
        with self._lock:
            sold_ids = {id(p) for p in sold_positions}
            self._positions = [p for p in self._positions if id(p) not in sold_ids]

        # ── Phase 2: wallet scan for untracked tokens ──
        # Exclude both still-tracked AND just-sold tokens from the scan
        already_handled = {p.token_id for p in self._positions} | {p.token_id for p in sold_positions}
        untracked = self._scan_wallet_tokens()
        for tok, shares in untracked:
            if tok in already_handled:
                continue
            filled, price, oid = self._client.market_sell(tok, shares)
            if filled:
                results.append({
                    "token": tok[:12], "status": "sold_untracked",
                    "price": round(price, 4), "shares": shares,
                })
            else:
                results.append({"token": tok[:12], "status": "sell_failed"})

        logger.info("Liquidation complete: %d positions processed", len(results))
        return results

    def _scan_wallet_tokens(self) -> List[tuple]:
        """Scan wallet for any conditional tokens with balance > 0."""
        if self._client._live_client is None:
            return []
        from py_clob_client.clob_types import AssetType, BalanceAllowanceParams
        try:
            raw = self._client._live_client.get_trades()
            trades = raw if isinstance(raw, list) else raw.get("data", [])
        except Exception as e:
            logger.warning("Wallet scan get_trades failed: %s", e)
            return []

        token_ids = {t.get("asset_id") for t in trades if t.get("side") == "BUY"}
        found = []
        for tok in token_ids:
            if not tok:
                continue
            try:
                bal = self._client._live_client.get_balance_allowance(
                    params=BalanceAllowanceParams(
                        asset_type=AssetType.CONDITIONAL, token_id=tok
                    )
                )
                shares = float(bal.get("balance", "0")) / 1e6
                if shares > 0.01:
                    found.append((tok, round(shares, 4)))
            except Exception as e:
                logger.debug("Wallet scan balance check failed for %s: %s", tok[:12] if tok else "?", e)
                continue
        return found

    # ── Internal ─────────────────────────────────────────────────────────────

    def _get_token_balance(self, token_id: str) -> Optional[float]:
        """Query on-chain balance of a conditional token. Returns shares or None."""
        if self._client._live_client is None:
            return None
        try:
            from py_clob_client.clob_types import AssetType, BalanceAllowanceParams
            resp = self._client._live_client.get_balance_allowance(
                params=BalanceAllowanceParams(
                    asset_type=AssetType.CONDITIONAL, token_id=token_id
                )
            )
            return float(resp.get("balance", "0")) / 1e6
        except Exception as e:
            logger.debug("Token balance check failed for %s: %s", token_id[:12], e)
            return None

    def _record(self, pos: LivePosition, exit_price: float, record_trade_fn, reason: str):

        pnl = pos.shares * exit_price - pos.size_usdc
        win = pnl > 0
        record = Trade(
            id=pos.trade_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
            symbol=pos.symbol,
            direction=pos.direction,
            size_usdc=round(pos.size_usdc, 4),
            entry_prob=round(pos.entry_prob, 4),
            exit_prob=round(exit_price, 4),
            pnl=round(pnl, 4),
            win=win,
            resolved=True,
            market_id=pos.market_id,
            contract_name=pos.contract_name,
            strategy=pos.strategy,
        )
        record_trade_fn(record)
        logger.info(
            "Live trade closed [%s]: %s %s pnl=%.4f (entry=%.3f exit=%.3f reason=%s)",
            pos.symbol, pos.direction, "WIN" if win else "LOSS",
            pnl, pos.entry_prob, exit_price, reason,
        )

    @property
    def open_count(self) -> int:
        with self._lock:
            return len(self._positions)

    def has_open_trade(self, symbol: str, direction: str) -> bool:
        with self._lock:
            return any(p.symbol == symbol and p.direction == direction for p in self._positions)
