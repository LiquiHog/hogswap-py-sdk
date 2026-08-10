"""HOGSWAP v1 SDK — the async client.

``AsyncHogswapClient`` exposes the exact same surface as
:class:`hogswap.HogswapClient`, awaitable. Each request runs the sync
core in a worker thread via ``asyncio.to_thread`` — real concurrency
(the GIL is released during socket I/O), zero extra dependencies, one
implementation to keep correct.

The x402 orchestrators (:meth:`AsyncHogswapClient.pay_invoice`,
:meth:`AsyncHogswapClient.topup_with_assets`) re-run the (small)
orchestration loop natively in async so your ``sign`` / ``submit``
callables may be either regular functions or coroutine functions.
"""

from __future__ import annotations

import asyncio
import inspect
import time
from typing import Any, Callable, Dict, Mapping, Optional, Sequence

from ._http import Transport
from .client import HogswapClient, SignGroupFn, SubmitGroupFn, _fn
from .constants import DEFAULT_BASE_URL
from .errors import ApiError


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


class AsyncHogswapClient:
    """Async client for the HOGSWAP v1 router API. Same constructor
    options and method surface as :class:`hogswap.HogswapClient`; every
    method is a coroutine."""

    def __init__(self, *, base_url: str = DEFAULT_BASE_URL,
                 sender: Optional[str] = None, api_key: Optional[str] = None,
                 transport: Optional[Transport] = None,
                 timeout: float = 30.0) -> None:
        self._sync = HogswapClient(base_url=base_url, sender=sender,
                                   api_key=api_key, transport=transport,
                                   timeout=timeout)

    # ── shared config ────────────────────────────────────────────────

    @property
    def base_url(self) -> str:
        return self._sync.base_url

    @property
    def sender(self) -> Optional[str]:
        return self._sync.sender

    @property
    def api_key(self) -> Optional[str]:
        return self._sync.api_key

    def set_sender(self, address: Optional[str]) -> "AsyncHogswapClient":
        """Attach/replace the default sender wallet used for quotes."""
        self._sync.set_sender(address)
        return self

    def set_api_key(self, key: Optional[str]) -> "AsyncHogswapClient":
        """Attach/replace the ``hsk_`` API key sent with every request."""
        self._sync.set_api_key(key)
        return self

    # ── trading ──────────────────────────────────────────────────────

    async def swap_quote(self, **p: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.swap_quote`."""
        return await asyncio.to_thread(lambda: self._sync.swap_quote(**p))

    async def exact_out_quote(self, **p: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.exact_out_quote`."""
        return await asyncio.to_thread(lambda: self._sync.exact_out_quote(**p))

    async def multi_input_quote(self, **p: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.multi_input_quote`."""
        return await asyncio.to_thread(lambda: self._sync.multi_input_quote(**p))

    async def basket_quote(self, **p: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.basket_quote`."""
        return await asyncio.to_thread(lambda: self._sync.basket_quote(**p))

    async def lp_mint_quote(self, **p: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.lp_mint_quote`."""
        return await asyncio.to_thread(lambda: self._sync.lp_mint_quote(**p))

    async def lp_redeem_quote(self, **p: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.lp_redeem_quote`."""
        return await asyncio.to_thread(lambda: self._sync.lp_redeem_quote(**p))

    async def execute(self, *, quote_id: str, user_address: str) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.execute`."""
        return await asyncio.to_thread(
            lambda: self._sync.execute(quote_id=quote_id, user_address=user_address))

    async def swap(self, *, user_address: str, **quote_params: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.swap`."""
        return await asyncio.to_thread(
            lambda: self._sync.swap(user_address=user_address, **quote_params))

    # ── x402: credits + the universal pay rail ───────────────────────

    async def register(self, *, address: str) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.register`."""
        return await asyncio.to_thread(lambda: self._sync.register(address=address))

    async def register_verify(self, *, address: str, challenge: str,
                              signature_b64: str) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.register_verify`."""
        return await asyncio.to_thread(
            lambda: self._sync.register_verify(address=address, challenge=challenge,
                                               signature_b64=signature_b64))

    async def credit_balance(self) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.credit_balance`."""
        return await asyncio.to_thread(self._sync.credit_balance)

    async def credit_offer(self, *, usdc_micro: int) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.credit_offer`."""
        return await asyncio.to_thread(
            lambda: self._sync.credit_offer(usdc_micro=usdc_micro))

    async def payable_assets(self) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.payable_assets`."""
        return await asyncio.to_thread(self._sync.payable_assets)

    async def pay_x402_build(self, *, invoice: Mapping[str, Any],
                             user_address: str,
                             inputs: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.pay_x402_build`."""
        return await asyncio.to_thread(
            lambda: self._sync.pay_x402_build(invoice=invoice,
                                              user_address=user_address,
                                              inputs=inputs))

    async def topup_build(self, *, nonce: str, user_address: str,
                          inputs: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.topup_build`."""
        return await asyncio.to_thread(
            lambda: self._sync.topup_build(nonce=nonce, user_address=user_address,
                                           inputs=inputs))

    async def pay_invoice(self, *, invoice: Mapping[str, Any], user_address: str,
                          inputs: Sequence[Mapping[str, Any]],
                          sign: SignGroupFn, submit: SubmitGroupFn) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.pay_invoice`. ``sign`` and
        ``submit`` may be sync callables or coroutine functions."""
        _fn(sign, "sign")
        _fn(submit, "submit")
        build = await self.pay_x402_build(invoice=invoice,
                                          user_address=user_address, inputs=inputs)
        receipts = []
        for g in build["groups"]:
            signed = await _maybe_await(sign(g["txns_b64"], g["purpose"]))
            result = await _maybe_await(submit(signed, g["purpose"]))
            receipts.append({"purpose": g["purpose"], "result": result})
        return {**build, "receipts": receipts}

    async def topup_with_assets(self, *, usdc_micro: int, user_address: str,
                                inputs: Sequence[Mapping[str, Any]],
                                sign: SignGroupFn, submit: SubmitGroupFn,
                                wait_for_credits: bool = True,
                                timeout_ms: int = 60_000,
                                poll_ms: int = 3_000) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.topup_with_assets`. ``sign``
        and ``submit`` may be sync callables or coroutine functions."""
        _fn(sign, "sign")
        _fn(submit, "submit")
        before = 0
        if wait_for_credits:
            b = (await self.credit_balance()).get("balance")
            before = b if b is not None else 0
        offer = await self.credit_offer(usdc_micro=usdc_micro)
        build = await self.topup_build(nonce=(offer or {}).get("nonce"),
                                       user_address=user_address, inputs=inputs)
        receipts = []
        for g in build["groups"]:
            signed = await _maybe_await(sign(g["txns_b64"], g["purpose"]))
            result = await _maybe_await(submit(signed, g["purpose"]))
            receipts.append({"purpose": g["purpose"], "result": result})
        balance = None
        if wait_for_credits:
            deadline = time.monotonic() + timeout_ms / 1000.0
            while time.monotonic() < deadline:
                b = (await self.credit_balance()).get("balance")
                balance = b if b is not None else 0
                if balance > before:
                    break
                await asyncio.sleep(poll_ms / 1000.0)
            if balance is not None and balance <= before:
                raise ApiError(
                    f"top-up paid but credits not visible within {timeout_ms}ms — "
                    f"they land ~1 block after the payment confirms; check "
                    f"credit_balance() shortly", status=0, detail={"offer": offer})
        return {"offer": offer, "receipts": receipts, "balance": balance}

    # ── watches: standing conditions + per-key SSE alerts (1.1.0) ───

    async def put_watch(self, **p: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.put_watch`."""
        return await asyncio.to_thread(lambda: self._sync.put_watch(**p))

    async def watches(self) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.watches`."""
        return await asyncio.to_thread(self._sync.watches)

    async def delete_watch(self, client_key: str) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.delete_watch`."""
        return await asyncio.to_thread(self._sync.delete_watch, client_key)

    def watch_stream_url(self, *, since_seq: Optional[int] = None) -> str:
        """See :meth:`hogswap.HogswapClient.watch_stream_url`."""
        return self._sync.watch_stream_url(since_seq=since_seq)

    async def watch_events(self, *, since_seq: Optional[int] = None,
                           timeout: float = 60.0):
        """Async iterator over the per-key SSE alert stream — the sync
        reader runs in a worker thread and events bridge through an
        asyncio queue. Same semantics as the sync generator (hello
        first, at-least-once, de-dupe by seq). Note: abandoning the
        iterator leaves the reader thread to exit on its next socket
        timeout (≤ ``timeout`` seconds) — harmless, but prefer letting
        the stream end or bounding it yourself."""
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=256)
        end = object()

        def _pump() -> None:
            try:
                for ev in self._sync.watch_events(since_seq=since_seq,
                                                  timeout=timeout):
                    loop.call_soon_threadsafe(q.put_nowait, ev)
            except BaseException as e:                       # noqa: BLE001
                loop.call_soon_threadsafe(q.put_nowait, e)
                return
            loop.call_soon_threadsafe(q.put_nowait, end)

        import threading
        threading.Thread(target=_pump, daemon=True).start()
        while True:
            item = await q.get()
            if item is end:
                return
            if isinstance(item, BaseException):
                raise item
            yield item

    # ── market data (all cached ~5s at the edge) ─────────────────────

    async def health(self) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.health`."""
        return await asyncio.to_thread(self._sync.health)

    async def assets(self, **p: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.assets`."""
        return await asyncio.to_thread(lambda: self._sync.assets(**p))

    async def asset(self, asset_id: int) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.asset`."""
        return await asyncio.to_thread(self._sync.asset, asset_id)

    async def prices(self, ids: Sequence[int]) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.prices`."""
        return await asyncio.to_thread(self._sync.prices, ids)

    async def assets_tvl(self, ids: Sequence[int]) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.assets_tvl`."""
        return await asyncio.to_thread(self._sync.assets_tvl, ids)

    async def asset_pools(self, asset_id: int, **p: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.asset_pools`."""
        return await asyncio.to_thread(lambda: self._sync.asset_pools(asset_id, **p))

    async def pools(self, **params: Any) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.pools`."""
        return await asyncio.to_thread(lambda: self._sync.pools(**params))

    async def pool(self, pool_id: int) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.pool`."""
        return await asyncio.to_thread(self._sync.pool, pool_id)

    async def stamm_pools(self) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.stamm_pools`."""
        return await asyncio.to_thread(self._sync.stamm_pools)

    async def lp(self, asset_id: int, *,
                 amount: Optional[int] = None) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.lp`."""
        return await asyncio.to_thread(
            lambda: self._sync.lp(asset_id, amount=amount))

    async def pair(self, asset_a: int, asset_b: int) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.pair`."""
        return await asyncio.to_thread(self._sync.pair, asset_a, asset_b)

    async def price(self, asset_id: int) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.price`."""
        return await asyncio.to_thread(self._sync.price, asset_id)

    async def price_anchors(self) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.price_anchors`."""
        return await asyncio.to_thread(self._sync.price_anchors)

    async def staking_assets(self) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.staking_assets`."""
        return await asyncio.to_thread(self._sync.staking_assets)

    async def tvl(self) -> Dict[str, Any]:
        """See :meth:`hogswap.HogswapClient.tvl`."""
        return await asyncio.to_thread(self._sync.tvl)
