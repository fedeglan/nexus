"""
Polymarket CLOB order execution client.

Wraps py-clob-client for live order placement, cancellation, and balance queries.
In paper mode all order methods are no-ops.
"""
import logging
import time as _t
from typing import Optional, Tuple

import config as _cfg

logger = logging.getLogger(__name__)

# Polymarket CTF (ERC-1155) and Exchange contract addresses on Polygon.
_CTF_ADDRESS = "0x4D97DCd97eC945f40cF65F87097ACe5EA0476045"
_SPENDERS = [
    ("Exchange",         "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"),
    ("NegRisk Exchange", "0xC5d563A36AE78145C45a50134d48A1215220f80a"),
    ("NegRisk Adapter",  "0xd91E80cF2E7be2e162c6513ceD06f1dD0dA35296"),
]
_CTF_ABI = [
    {
        "inputs": [{"name": "operator", "type": "address"}, {"name": "approved", "type": "bool"}],
        "name": "setApprovalForAll",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function",
    },
    {
        "inputs": [{"name": "account", "type": "address"}, {"name": "operator", "type": "address"}],
        "name": "isApprovedForAll",
        "outputs": [{"name": "", "type": "bool"}],
        "stateMutability": "view",
        "type": "function",
    },
]

# USDC on Polygon (PoS bridged)
_USDC_ADDRESS = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"
_ERC20_ABI = [
    {
        "inputs": [{"name": "spender", "type": "address"}, {"name": "amount", "type": "uint256"}],
        "name": "approve",
        "outputs": [{"name": "", "type": "bool"}],
        "stateMutability": "nonpayable",
        "type": "function",
    },
    {
        "inputs": [{"name": "owner", "type": "address"}, {"name": "spender", "type": "address"}],
        "name": "allowance",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
]
_MAX_UINT256 = 2**256 - 1


class PolymarketClient:
    """
    Wrapper around py-clob-client for live order execution.
    Provides: balance fetch, limit buy, limit sell, cancel, order status.
    In paper mode all order methods are no-ops.
    """

    def __init__(self, paper_mode: bool = True):
        self.paper_mode = paper_mode
        self._live_client = None
        if not paper_mode:
            self._init_live()

    def _init_live(self) -> None:
        try:
            from py_clob_client.client import ClobClient
            from py_clob_client.constants import POLYGON

            pk = _cfg.sanitize_hex(_cfg.POLYMARKET_PK)

            # Step 1: init with Level 1 auth (PK only) to derive API creds
            client = ClobClient(
                host=_cfg.POLYMARKET_HOST,
                key=pk,
                chain_id=POLYGON,
            )
            creds = client.create_or_derive_api_creds()
            if creds is None:
                raise RuntimeError("Failed to derive API credentials from private key")

            # Step 2: re-init with full Level 2 auth
            client.set_api_creds(creds)
            self._live_client = client

            logger.info("Polymarket live client initialized (API creds derived from PK)")
            self._ensure_usdc_allowance(pk)
            self._ensure_ctf_approval(pk)
        except Exception as e:
            logger.error("Failed to init live Polymarket client: %s", e)
            self._live_client = None

    # ── USDC ERC-20 allowance ────────────────────────────────────────────

    def _ensure_usdc_allowance(self, private_key: str) -> None:
        """
        Ensure all exchange contracts have max USDC allowance so buy orders
        don't fail with 'not enough balance / allowance'.
        """
        try:
            from web3 import Web3
            from eth_account import Account

            w3 = None
            for rpc in [_cfg.POLYGON_RPC_URL, "https://polygon-bor-rpc.publicnode.com"]:
                try:
                    candidate = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 10}))
                    if candidate.is_connected():
                        w3 = candidate
                        break
                except Exception:
                    continue
            if w3 is None:
                logger.warning("No Polygon RPC reachable — skipping USDC allowance check")
                return

            account = Account.from_key(private_key)
            usdc = w3.eth.contract(
                address=Web3.to_checksum_address(_USDC_ADDRESS), abi=_ERC20_ABI
            )

            for label, spender in _SPENDERS:
                cs = Web3.to_checksum_address(spender)
                try:
                    current = usdc.functions.allowance(account.address, cs).call()
                    # If allowance > 1000 USDC (1e9 raw), consider it sufficient
                    if current > 1_000_000_000:
                        logger.info("USDC %s allowance already sufficient (%d)", label, current)
                        continue

                    logger.info("Approving USDC for %s (current allowance: %d)...", label, current)
                    tx = usdc.functions.approve(cs, _MAX_UINT256).build_transaction({
                        "from": account.address,
                        "nonce": w3.eth.get_transaction_count(account.address),
                        "gasPrice": int(w3.eth.gas_price * 1.2),
                        "gas": 60000,
                        "chainId": 137,
                    })
                    signed = account.sign_transaction(tx)
                    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
                    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
                    if receipt.status == 1:
                        logger.info("USDC %s approved (block %d)", label, receipt.blockNumber)
                    else:
                        logger.error("USDC %s approval FAILED (block %d)", label, receipt.blockNumber)
                    _t.sleep(2)
                except Exception as e:
                    logger.warning("USDC %s allowance check/set failed: %s", label, e)
        except Exception as e:
            logger.warning("USDC allowance setup failed: %s", e)

    # ── ERC-1155 approval ─────────────────────────────────────────────────

    def _ensure_ctf_approval(self, private_key: str) -> None:
        """
        Ensure all exchange contracts have setApprovalForAll on the CTF contract.
        Only sends a tx for each spender that isn't already approved.
        """
        try:
            from web3 import Web3
            from eth_account import Account

            w3 = None
            for rpc in [_cfg.POLYGON_RPC_URL, "https://polygon-bor-rpc.publicnode.com"]:
                try:
                    candidate = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 10}))
                    if candidate.is_connected():
                        w3 = candidate
                        break
                except Exception:
                    continue
            if w3 is None:
                logger.warning("No Polygon RPC reachable — skipping CTF approval check")
                return

            account = Account.from_key(private_key)
            ctf = w3.eth.contract(
                address=Web3.to_checksum_address(_CTF_ADDRESS), abi=_CTF_ABI
            )

            for label, spender in _SPENDERS:
                cs = Web3.to_checksum_address(spender)
                try:
                    already = ctf.functions.isApprovedForAll(account.address, cs).call()
                    if already:
                        logger.info("CTF %s approval already set", label)
                        continue

                    logger.info("Setting CTF setApprovalForAll for %s...", label)
                    tx = ctf.functions.setApprovalForAll(cs, True).build_transaction({
                        "from": account.address,
                        "nonce": w3.eth.get_transaction_count(account.address),
                        "gasPrice": int(w3.eth.gas_price * 1.2),
                        "gas": 80000,
                        "chainId": 137,
                    })
                    signed = account.sign_transaction(tx)
                    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
                    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
                    if receipt.status == 1:
                        logger.info("CTF %s approved (block %d)", label, receipt.blockNumber)
                    else:
                        logger.error("CTF %s approval FAILED (block %d)", label, receipt.blockNumber)
                    _t.sleep(2)
                except Exception as e:
                    logger.warning("CTF %s approval failed: %s", label, e)
        except Exception as e:
            logger.warning("CTF approval check/set failed: %s", e)

    # ── Balance ──────────────────────────────────────────────────────────

    def get_usdc_balance(self) -> Optional[float]:
        """Return wallet USDC balance available in the Polymarket exchange."""
        if self.paper_mode or self._live_client is None:
            return None
        try:
            from py_clob_client.clob_types import AssetType, BalanceAllowanceParams
            resp = self._live_client.get_balance_allowance(
                params=BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
            )
            raw = resp.get("balance", "0")
            return float(raw) / 1e6  # USDC has 6 decimals
        except Exception as e:
            logger.error("Balance fetch failed: %s", e)
            return None

    # ── Orders ───────────────────────────────────────────────────────────

    def place_buy_order(
        self,
        token_id: str,
        shares: float,
        price: float,
    ) -> Optional[str]:
        """Place a GTC limit buy order. Returns order ID or None on failure."""
        if self.paper_mode:
            return f"paper-buy-{token_id[:8]}"
        if self._live_client is None:
            return None
        try:
            from py_clob_client.clob_types import OrderArgs, OrderType
            from py_clob_client.order_builder.constants import BUY
            order_args = OrderArgs(
                token_id=token_id,
                price=round(price, 4),
                size=round(shares, 4),
                side=BUY,
            )
            signed = self._live_client.create_order(order_args)
            resp = self._live_client.post_order(signed, OrderType.GTC)
            order_id = resp.get("orderID") or resp.get("order_id")
            logger.info("Buy order placed: %s shares=%.4f price=%.3f -> id=%s",
                        token_id[:12], shares, price, order_id)
            return order_id
        except Exception as e:
            logger.error("Buy order failed for %s: %s", token_id[:12], e)
            return None

    def place_sell_order(
        self,
        token_id: str,
        shares: float,
        price: float,
    ) -> Optional[str]:
        """Place a GTC limit sell order. Returns order ID or None on failure."""
        if self.paper_mode:
            return f"paper-sell-{token_id[:8]}"
        if self._live_client is None:
            return None
        try:
            from py_clob_client.clob_types import OrderArgs, OrderType
            from py_clob_client.order_builder.constants import SELL
            order_args = OrderArgs(
                token_id=token_id,
                price=round(price, 4),
                size=round(shares, 4),
                side=SELL,
            )
            signed = self._live_client.create_order(order_args)
            resp = self._live_client.post_order(signed, OrderType.GTC)
            order_id = resp.get("orderID") or resp.get("order_id")
            logger.info("Sell order placed: %s shares=%.4f price=%.3f -> id=%s",
                        token_id[:12], shares, price, order_id)
            return order_id
        except Exception as e:
            logger.error("Sell order failed for %s: %s", token_id[:12], e)
            return None

    def cancel_order(self, order_id: str) -> bool:
        """Cancel an open order. Returns True if successful."""
        if self.paper_mode or self._live_client is None or order_id.startswith("paper-"):
            return True
        try:
            self._live_client.cancel(order_id)
            logger.info("Order canceled: %s", order_id)
            return True
        except Exception as e:
            logger.warning("Cancel failed for %s: %s", order_id, e)
            return False

    def cancel_all_orders(self) -> bool:
        """Cancel all open orders on the exchange."""
        if self.paper_mode or self._live_client is None:
            return True
        try:
            resp = self._live_client.cancel_all()
            logger.info("cancel_all: %s", resp)
            return True
        except Exception as e:
            logger.error("cancel_all failed: %s", e)
            return False

    def market_sell(self, token_id: str, shares: float) -> Tuple[bool, float, str]:
        """
        Aggressive market sell. Tries FOK first, then FAK, then limit at bid-0.03.
        Returns (filled, exit_price, order_id).
        """
        if self.paper_mode or self._live_client is None:
            return (False, 0.0, "")

        from py_clob_client.clob_types import MarketOrderArgs, OrderType
        from py_clob_client.order_builder.constants import SELL

        rounded = round(shares, 4)

        for otype in (OrderType.FOK, OrderType.FAK):
            try:
                signed = self._live_client.create_market_order(
                    MarketOrderArgs(token_id=token_id, amount=rounded, side=SELL)
                )
                resp = self._live_client.post_order(signed, otype)
                if resp.get("success"):
                    price = float(resp.get("takingAmount", 0)) / max(rounded, 0.0001)
                    oid = resp.get("orderID", "")
                    logger.info("market_sell %s: %s filled %.4f shares -> $%.4f",
                                otype, token_id[:12], rounded, float(resp.get("takingAmount", 0)))
                    return (True, price, oid)
            except Exception as e:
                logger.debug("market_sell %s failed for %s: %s", otype, token_id[:12], e)

        # Fallback: aggressive limit sell at mid - 0.03
        try:
            mid_resp = self._live_client.get_midpoint(token_id=token_id)
            mid = float(mid_resp.get("mid", 0.5)) if isinstance(mid_resp, dict) else float(mid_resp)
            price = max(0.01, mid - 0.03)
            oid = self.place_sell_order(token_id, shares, price)
            if oid:
                logger.info("market_sell fallback limit: %s %.4f shares @ %.3f -> %s",
                            token_id[:12], rounded, price, oid)
                return (True, price, oid)
        except Exception as e:
            logger.error("market_sell fallback limit failed for %s: %s", token_id[:12], e)

        return (False, 0.0, "")

    def get_order_status(self, order_id: str) -> str:
        """
        Return order status string.
        Possible values: "LIVE", "MATCHED", "CANCELED", "UNKNOWN"
        """
        if self.paper_mode or order_id.startswith("paper-"):
            return "MATCHED"
        if self._live_client is None:
            return "UNKNOWN"
        try:
            resp = self._live_client.get_order(order_id)
            return resp.get("status", "UNKNOWN")
        except Exception as e:
            logger.warning("Order status fetch failed for %s: %s", order_id, e)
            return "UNKNOWN"
