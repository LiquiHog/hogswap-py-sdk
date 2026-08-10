"""HOGSWAP v1 SDK — the sync client.

Zero dependencies; HTTP via the standard library only. All methods
return the API's JSON verbatim (snake_case fields — see docs/API.md in
the repo), so the SDK never drifts from the documented wire format.

The two-step trade flow:
  1. quote   — plan the route, get a ``quote_id`` + expected numbers.
  2. execute — turn the quote into UNSIGNED transactions. Your app
     has the user's wallet sign them and submits to any algod node.
     The API never holds keys and never broadcasts.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence
from urllib.parse import urlencode

from ._http import Transport, default_transport, request_json
from .constants import DEFAULT_BASE_URL
from .errors import ApiError, PaymentRequiredError, ValidationError

#: Callback types for the non-custodial orchestrators. ``sign`` is
#: given one group's base64 unsigned txns + its purpose and returns
#: whatever ``submit`` accepts; ``submit`` broadcasts ONE group.
SignGroupFn = Callable[[List[str], str], Any]
SubmitGroupFn = Callable[[Any, str], Any]

_MAX_SAFE_INT = 2 ** 53 - 1  # amounts travel as JSON numbers (IEEE doubles)


class HogswapClient:
    """Sync client for the HOGSWAP v1 router API.

    :param base_url: API host (default: production).
    :param sender: Default wallet address attached to every quote — the
        API then prices that wallet's HOG-holdings fee discount exactly.
        Set/replace anytime via :meth:`set_sender`.
    :param api_key: ``hsk_`` bearer key for the paid tier (sent as
        ``X-API-Key`` on every request). Self-issue one with
        :meth:`register` + :meth:`register_verify` — no signup, no human.
    :param transport: Custom HTTP transport (tests, proxies) — a callable
        ``(url, method, headers, body, timeout) -> TransportResponse``.
    :param timeout: Per-request timeout in seconds.
    """

    def __init__(self, *, base_url: str = DEFAULT_BASE_URL,
                 sender: Optional[str] = None, api_key: Optional[str] = None,
                 transport: Optional[Transport] = None,
                 timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.sender = sender
        self.api_key = api_key
        self._transport: Transport = transport if transport is not None else default_transport
        self._timeout = timeout

    def set_sender(self, address: Optional[str]) -> "HogswapClient":
        """Attach/replace the default sender wallet used for quotes."""
        self.sender = address or None
        return self

    def set_api_key(self, key: Optional[str]) -> "HogswapClient":
        """Attach/replace the ``hsk_`` API key sent with every request."""
        self.api_key = key or None
        return self

    # ── trading ──────────────────────────────────────────────────────

    def swap_quote(self, *, asset_in: int, asset_out: int, amount_in: int,
                   slippage_bps: int = 50, max_hops: int = 3,
                   cover_algo_fee: bool = False,
                   max_legs: Optional[int] = None,
                   sender: Optional[str] = None) -> Dict[str, Any]:
        """Quote a swap: ``amount_in`` of ``asset_in`` → ``asset_out``.

        :param asset_in: input asset id (0 = ALGO)
        :param asset_out: output asset id
        :param amount_in: amount in BASE UNITS
        :param slippage_bps: slippage tolerance (50 = 0.5%)
        :param cover_algo_fee: deliver an ALGO rebate covering network
            fees alongside the output
        :param max_legs: caller-capped route complexity (1-16): bound
            the TOTAL leg count, parallel pool splits included —
            ``max_hops`` bounds path DEPTH only. For callers that
            replay the session under their own resource budget
            (contract vaults, composed groups). The planner re-solves
            to fit — slightly worse price at size; 404 when nothing
            fits.
        :param sender: overrides the client default
        :returns: quote response (see docs/API.md) — ``expected_out`` /
            ``min_out_at_slippage`` are what the contract actually
            delivers (routing fee already included).
        """
        body = {
            "asset_in": _int(asset_in, "asset_in"),
            "asset_out": _int(asset_out, "asset_out"),
            "amount_in": _int(amount_in, "amount_in"),
            "slippage_bps": _bps(slippage_bps),
            "max_hops": _hops(max_hops),
            "cover_algo_fee": cover_algo_fee,
        }
        if max_legs is not None:
            body["max_legs"] = _legs(max_legs)
        return self._quote(body, sender)

    def exact_out_quote(self, *, asset_in: int, asset_out: int, amount_out: int,
                        slippage_bps: int = 50, max_hops: int = 3,
                        sender: Optional[str] = None) -> Dict[str, Any]:
        """Quote for an exact OUTPUT: the minimum input whose on-chain
        floor covers ``amount_out``. Response's ``amount_in`` is the
        required input."""
        return self._quote({
            "asset_in": _int(asset_in, "asset_in"),
            "asset_out": _int(asset_out, "asset_out"),
            "amount_out": _int(amount_out, "amount_out"),
            "slippage_bps": _bps(slippage_bps),
            "max_hops": _hops(max_hops),
        }, sender)

    def multi_input_quote(self, *, inputs: Sequence[Mapping[str, Any]],
                          asset_out: int, slippage_bps: int = 50,
                          max_hops: int = 3,
                          sender: Optional[str] = None) -> Dict[str, Any]:
        """Consolidate 2-4 input assets into one output in a single
        atomic group ("dust consolidation").

        :param inputs: entries of ``{"asset_id": int, "amount": int}``
        """
        return self._quote({
            "inputs": [{
                "asset_id": _int(e.get("asset_id"), "inputs[].asset_id"),
                "amount": _int(e.get("amount"), "inputs[].amount"),
            } for e in (inputs or [])],
            "asset_out": _int(asset_out, "asset_out"),
            "slippage_bps": _bps(slippage_bps),
            "max_hops": _hops(max_hops),
        }, sender)

    def basket_quote(self, *, asset_in: int, amount_in: int, asset_out: int,
                     extra_outputs: Sequence[Mapping[str, Any]],
                     slippage_bps: int = 50, max_hops: int = 3,
                     sender: Optional[str] = None) -> Dict[str, Any]:
        """One input → primary output + 1-3 exact-amount secondary
        outputs ("basket"). Secondaries are delivered fee-free at least
        at their target amounts; the primary receives the remainder.

        :param extra_outputs: entries of ``{"asset_id": int, "amount": int}``
        """
        return self._quote({
            "asset_in": _int(asset_in, "asset_in"),
            "amount_in": _int(amount_in, "amount_in"),
            "asset_out": _int(asset_out, "asset_out"),
            "extra_outputs": [{
                "asset_id": _int(e.get("asset_id"), "extra_outputs[].asset_id"),
                "amount": _int(e.get("amount"), "extra_outputs[].amount"),
            } for e in (extra_outputs or [])],
            "slippage_bps": _bps(slippage_bps),
            "max_hops": _hops(max_hops),
        }, sender)

    def lp_mint_quote(self, *, pool_app_id: int, tier_index: int,
                      amount_a: Optional[int] = None,
                      amount_b: Optional[int] = None,
                      external_inputs: Optional[Sequence[Mapping[str, Any]]] = None,
                      slippage_bps: int = 100,
                      sender: Optional[str] = None) -> Dict[str, Any]:
        """Quote adding liquidity to a STAMM pool tier. Provide EITHER
        pool assets (``amount_a``/``amount_b``) OR 1-2 ``external_inputs``
        in any other asset (the router converts cross-DEX to the tier
        ratio) — or mix."""
        body: Dict[str, Any] = {
            "mode": "LP_MINT",
            "pool_app_id": _int(pool_app_id, "pool_app_id"),
            "tier_index": _int(tier_index, "tier_index"),
            "slippage_bps": _bps(slippage_bps),
        }
        if amount_a is not None:
            body["amount_a"] = _int(amount_a, "amount_a")
        if amount_b is not None:
            body["amount_b"] = _int(amount_b, "amount_b")
        if external_inputs:
            body["external_inputs"] = [{
                "asset_id": _int(e.get("asset_id"), "external_inputs[].asset_id"),
                "amount": _int(e.get("amount"), "external_inputs[].amount"),
            } for e in external_inputs]
        return self._quote(body, sender)

    def lp_redeem_quote(self, *, pool_app_id: int, tier_index: int,
                        lp_amount: int, target_asset: int,
                        slippage_bps: int = 100,
                        sender: Optional[str] = None) -> Dict[str, Any]:
        """Quote removing liquidity: burn ``lp_amount`` LP tokens and
        receive ``target_asset`` (a pool asset, or ANY asset — the
        router converts)."""
        return self._quote({
            "mode": "LP_REDEEM",
            "pool_app_id": _int(pool_app_id, "pool_app_id"),
            "tier_index": _int(tier_index, "tier_index"),
            "lp_amount": _int(lp_amount, "lp_amount"),
            "target_asset": _int(target_asset, "target_asset"),
            "slippage_bps": _bps(slippage_bps),
        }, sender)

    def execute(self, *, quote_id: str, user_address: str) -> Dict[str, Any]:
        """Build the UNSIGNED transaction group for a quote. Sign every
        transaction with the user's wallet and submit the group to algod.

        Notes: a quote_id expires ~30s after issue and funds at most 5
        builds. Call execute right before prompting the wallet so the
        group is built against fresh chain state.

        :param quote_id: from any quote method
        :param user_address: the wallet that will sign
        :returns: ``{"txns_b64": [...], "group_id": str | None, "raw": {...}}``
            — ``txns_b64`` are base64 msgpack-encoded unsigned
            transactions in group order.
        """
        if not quote_id or not isinstance(quote_id, str):
            raise ValidationError("execute() requires quote_id (from a quote method)")
        if not user_address or not isinstance(user_address, str):
            raise ValidationError("execute() requires user_address (the signing wallet)")
        raw = self._post("/execute", {
            "quote_id": quote_id,
            "user_address": user_address,
        })
        return {
            "txns_b64": [t.get("txn_b64") for t in (raw.get("unsigned_group") or [])],
            "group_id": raw.get("group_id_b64"),
            "raw": raw,
        }

    def swap(self, *, user_address: str, **quote_params: Any) -> Dict[str, Any]:
        """Convenience one-shot: swap quote + execute. Returns
        ``{"quote", "txns_b64", "group_id"}`` ready for wallet signing.
        ``user_address`` is authoritative — it is both the quote's
        sender (fee-discount pricing) and the account the group is
        built for; a ``sender`` in the params is ignored."""
        if not user_address:
            raise ValidationError("swap() requires user_address")
        quote_params.pop("sender", None)
        quote = self.swap_quote(sender=user_address, **quote_params)
        built = self.execute(quote_id=quote["quote_id"], user_address=user_address)
        return {"quote": quote, "txns_b64": built["txns_b64"],
                "group_id": built["group_id"]}

    # ── x402: credits + the universal pay rail ───────────────────────
    #
    # The paid tier and the payment rail. Everything here is strictly
    # non-custodial: build methods return UNSIGNED transactions; the
    # orchestrators (pay_invoice, topup_with_assets) take ``sign`` and
    # ``submit`` callables so keys never touch the SDK. NEVER pass a
    # mnemonic or private key to any SDK method.

    def register(self, *, address: str) -> Dict[str, Any]:
        """Self-service API key, step 1 of 2 — zero human, zero email.
        Returns ``{"challenge", "expires_unix", ...}``; sign the exact
        challenge string bytes with the address's key (e.g. algosdk
        ``sign_bytes``), then call :meth:`register_verify`."""
        _addr(address, "address")
        return self._post("/credits/register", {"address": address})

    def register_verify(self, *, address: str, challenge: str,
                        signature_b64: str) -> Dict[str, Any]:
        """Self-service key issuance, step 2 of 2. Returns your key ONCE
        (``{"api_key", ...}``) — store it yourself, it is not
        recoverable. Call ``set_api_key(res["api_key"])`` to start
        using it."""
        _addr(address, "address")
        if not challenge or not signature_b64:
            raise ValidationError("register_verify() requires challenge and signature_b64")
        return self._post("/credits/register/verify", {
            "address": address, "challenge": challenge,
            "signature_b64": signature_b64,
        })

    def credit_balance(self) -> Dict[str, Any]:
        """Credit balance + per-endpoint weights for the attached key."""
        return self._get("/credits/balance")

    def credit_offer(self, *, usdc_micro: int) -> Dict[str, Any]:
        """Create a credit top-up and return the x402 OFFER (the API
        responds HTTP 402 by design — that IS the payment instruction,
        not an error; this method unwraps it). ``offer["accepts"][0]``
        is a plain USDC transfer; pay it with any asset via
        :meth:`pay_invoice`, or use :meth:`topup_with_assets` to do
        offer→build→submit in one call.

        :param usdc_micro: top-up size in µUSDC
        """
        try:
            return self._post("/credits/topup", {
                "usdc_micro": _int(usdc_micro, "usdc_micro"),
            })
        except PaymentRequiredError as e:
            return e.offer

    def payable_assets(self) -> Dict[str, Any]:
        """Assets accepted as payment inputs (price-confidence gated)."""
        return self._get("/pay/x402/assets")

    def pay_x402_build(self, *, invoice: Mapping[str, Any], user_address: str,
                       inputs: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Build unsigned groups paying an Algorand-settled x402
        invoice — ANY recipient, ANY demanded asset — with any 1-4
        assets you hold.

        :param invoice: the 402's ``accepts`` entry you picked
            (``{scheme, network, asset, amount, pay_to, note?, ...}``
            — keep the ``note``, it carries the invoice nonce)
        :param user_address: the paying wallet
        :param inputs: 1-4 ``{"asset_id": int, "amount": int?}``
            entries; omit ``amount`` on a SINGLE input to have the
            exact-out solver find the minimum
        :returns: ``{"mode", "atomic", "groups": [{"purpose",
            "txns_b64"}], "raw"}``. Sign every txn, then submit the
            groups IN ORDER (swap first — its on-chain floor guarantees
            the payment is funded; ``direct`` mode is a single payment
            txn).
        """
        _addr(user_address, "user_address")
        if not isinstance(invoice, Mapping):
            raise ValidationError("pay_x402_build() requires the invoice (an x402 accepts entry)")
        raw = self._post("/pay/x402/build", {
            "invoice": dict(invoice),
            "user_address": user_address,
            "inputs": _inputs(inputs),
        })
        return _groups_result(raw)

    def topup_build(self, *, nonce: str, user_address: str,
                    inputs: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Build unsigned groups paying a pending credit top-up (from
        :meth:`credit_offer`) with any 1-4 assets. Same group semantics
        as :meth:`pay_x402_build`."""
        _addr(user_address, "user_address")
        if not nonce or not isinstance(nonce, str):
            raise ValidationError("topup_build() requires the offer's nonce")
        raw = self._post("/credits/topup/build", {
            "nonce": nonce, "user_address": user_address,
            "inputs": _inputs(inputs),
        })
        return _groups_result(raw)

    def pay_invoice(self, *, invoice: Mapping[str, Any], user_address: str,
                    inputs: Sequence[Mapping[str, Any]],
                    sign: SignGroupFn, submit: SubmitGroupFn) -> Dict[str, Any]:
        """One-shot: pay an x402 invoice end to end. Builds the groups,
        has YOUR callables sign and submit each one in order, and
        returns the receipts. The SDK never sees keys.

        :param sign: ``sign(txns_b64, purpose)`` — given base64 unsigned
            txns, return what ``submit`` accepts (e.g. signed blobs from
            your wallet)
        :param submit: ``submit(signed, purpose)`` — broadcast ONE group
            (e.g. algod send_raw_transaction + wait). Called once per
            group, in order; its return values are surfaced as receipts.
        """
        _fn(sign, "sign")
        _fn(submit, "submit")
        build = self.pay_x402_build(invoice=invoice, user_address=user_address,
                                    inputs=inputs)
        receipts = []
        for g in build["groups"]:
            signed = sign(g["txns_b64"], g["purpose"])
            receipts.append({"purpose": g["purpose"],
                             "result": submit(signed, g["purpose"])})
        return {**build, "receipts": receipts}

    def topup_with_assets(self, *, usdc_micro: int, user_address: str,
                          inputs: Sequence[Mapping[str, Any]],
                          sign: SignGroupFn, submit: SubmitGroupFn,
                          wait_for_credits: bool = True,
                          timeout_ms: int = 60_000,
                          poll_ms: int = 3_000) -> Dict[str, Any]:
        """One-shot credit top-up: offer → build → sign/submit each
        group in order → poll until the credits land. The complete 402
        loop — after this returns, retry whatever returned the 402.

        :param wait_for_credits: poll :meth:`credit_balance` until it
            rises (crediting lands ~1 block after the payment)
        :returns: ``{"offer", "receipts", "balance"}``
        """
        _fn(sign, "sign")
        _fn(submit, "submit")
        before = 0
        if wait_for_credits:
            b = self.credit_balance().get("balance")
            before = b if b is not None else 0
        offer = self.credit_offer(usdc_micro=usdc_micro)
        build = self.topup_build(nonce=(offer or {}).get("nonce"),
                                 user_address=user_address, inputs=inputs)
        receipts = []
        for g in build["groups"]:
            signed = sign(g["txns_b64"], g["purpose"])
            receipts.append({"purpose": g["purpose"],
                             "result": submit(signed, g["purpose"])})
        balance = None
        if wait_for_credits:
            deadline = time.monotonic() + timeout_ms / 1000.0
            while time.monotonic() < deadline:
                b = self.credit_balance().get("balance")
                balance = b if b is not None else 0
                if balance > before:
                    break
                time.sleep(poll_ms / 1000.0)
            if balance is not None and balance <= before:
                raise ApiError(
                    f"top-up paid but credits not visible within {timeout_ms}ms — "
                    f"they land ~1 block after the payment confirms; check "
                    f"credit_balance() shortly", status=0, detail={"offer": offer})
        return {"offer": offer, "receipts": receipts, "balance": balance}

    # ── market data (all cached ~5s at the edge) ─────────────────────

    def health(self) -> Dict[str, Any]:
        """Service health + uptime."""
        return self._get("/health")

    def assets(self, *, limit: int = 100, cursor: Optional[str] = None,
               q: Optional[str] = None,
               ids: Optional[Sequence[int]] = None) -> Dict[str, Any]:
        """List tradable assets (paginated; ``q`` searches
        name/unit/id) — or pass ``ids`` (list of asset ids, max 100) for
        a batch lookup that ignores paging and returns exactly those
        assets."""
        if ids is not None:
            return self._get("/assets", {"ids": _ids(ids)})
        return self._get("/assets", {"limit": limit, "cursor": cursor, "q": q})

    def asset(self, asset_id: int) -> Dict[str, Any]:
        """One asset's metadata + prices."""
        return self._get(f"/assets/{_int(asset_id, 'asset_id')}")

    def prices(self, ids: Sequence[int]) -> Dict[str, Any]:
        """Batch price lookup for up to 100 asset ids in one call."""
        return self._get("/prices", {"ids": _ids(ids)})

    def assets_tvl(self, ids: Sequence[int]) -> Dict[str, Any]:
        """Batch per-asset TVL summaries for up to 100 asset ids."""
        return self._get("/tvl/assets", {"ids": _ids(ids)})

    def asset_pools(self, asset_id: int, *, kind: Optional[int] = None,
                    min_tvl_algo_micro: Optional[int] = None) -> Dict[str, Any]:
        """Pools that trade an asset, sorted by TVL."""
        return self._get(f"/assets/{_int(asset_id, 'asset_id')}/pools", {
            "kind": kind, "min_tvl_algo_micro": min_tvl_algo_micro,
        })

    def pools(self, **params: Any) -> Dict[str, Any]:
        """List pools across every integrated DEX."""
        return self._get("/pools", params)

    def pool(self, pool_id: int) -> Dict[str, Any]:
        """One pool's detail."""
        return self._get(f"/pools/{_int(pool_id, 'pool_id')}")

    def stamm_pools(self) -> Dict[str, Any]:
        """STAMM pools with per-tier state (for LP flows)."""
        return self._get("/stamm/pools")

    def lp(self, asset_id: int, *,
           amount: Optional[int] = None) -> Dict[str, Any]:
        """Value an LP position (1.2.0).

        `amount` is in LP BASE units (what the account holds) and adds
        the position's USD value plus the redeemable amount of each
        underlying. Per-unit figures are per WHOLE LP token; values are
        a proportional-share redemption at analytics prices — no
        slippage, no exit fee, not a market quote. Fields are null
        rather than guessed when supply or a reserve price is missing.
        Raises 404 if the asset is not a known LP token; find ids via
        ``pools()[...]["lp_asset_id"]`` or, for STAMM, each
        ``stamm_pools()[...]["tier_breakdown"][...]["lp_asset_id"]``.
        """
        return self._get(f"/lp/{_int(asset_id, 'asset_id')}",
                         {"amount": amount})

    def pair(self, asset_a: int, asset_b: int) -> Dict[str, Any]:
        """Pair-level view between two assets."""
        return self._get(f"/pairs/{_int(asset_a, 'asset_a')}/{_int(asset_b, 'asset_b')}")

    def price(self, asset_id: int) -> Dict[str, Any]:
        """An asset's price in µALGO / µUSD with confidence."""
        return self._get(f"/price/{_int(asset_id, 'asset_id')}")

    def price_anchors(self) -> Dict[str, Any]:
        """The pricing engine's anchor assets."""
        return self._get("/prices/anchors")

    def staking_assets(self) -> Dict[str, Any]:
        """Liquid-staking assets (tALGO, xALGO, …) with rates."""
        return self._get("/staking-assets")

    def tvl(self) -> Dict[str, Any]:
        """Protocol-wide TVL."""
        return self._get("/tvl")

    # ── watches: standing conditions + per-key SSE alerts (1.1.0) ───
    #
    # Register a condition once, hold ONE outbound SSE connection, get
    # pushed an event the block it arms — stop polling. Requires an
    # api_key (self-issue via register/register_verify); watches are
    # FREE and never consume credits. Events are HINTS (numbers only,
    # no quote attached): re-quote at fire time — delivery is still
    # gated by your quote's on-chain floor.

    def put_watch(self, *, client_key: str, kind: str,
                  asset_in: Optional[int] = None,
                  asset_out: Optional[int] = None,
                  amount_in: Optional[int] = None,
                  min_out: Optional[int] = None,
                  margin_bps: Optional[int] = None,
                  asset_id: Optional[int] = None,
                  op: Optional[str] = None,
                  threshold_usd_micro: Optional[int] = None,
                  rearm_bps: Optional[int] = None,
                  cooldown_s: Optional[int] = None,
                  ttl_s: Optional[int] = None) -> Dict[str, Any]:
        """Register or REPLACE a watch — idempotent upsert by
        ``client_key`` (replacing resets its arming state).

        Kinds: ``"target"`` (size-aware — fires when the estimated
        output for ``amount_in`` of asset_in→asset_out, from per-block
        analytics prices minus the disclosed ``margin_bps`` haircut
        (default 30), crosses ``min_out``) and ``"price"`` (advisory —
        fires when the asset's µUSD price crosses
        ``threshold_usd_micro`` in direction ``op``, "gte"/"lte").

        Arming: edge-triggered one-shot; re-arms only after a
        ``rearm_bps`` retreat (default 25) AND ``cooldown_s`` elapsed
        (default 0). ``ttl_s`` (default 86400, max 7d) auto-expires
        the watch — refresh by re-upserting."""
        if not client_key or not isinstance(client_key, str):
            raise ValidationError("put_watch() requires client_key")
        body: Dict[str, Any] = {"client_key": client_key, "kind": kind}
        if kind == "target":
            body["asset_in"] = _int(asset_in, "asset_in")
            body["asset_out"] = _int(asset_out, "asset_out")
            body["amount_in"] = _int(amount_in, "amount_in")
            body["min_out"] = _int(min_out, "min_out")
        elif kind == "price":
            body["asset_id"] = _int(asset_id, "asset_id")
            body["op"] = op
            body["threshold_usd_micro"] = _int(
                threshold_usd_micro, "threshold_usd_micro")
        else:
            raise ValidationError(
                "put_watch() kind must be 'target' or 'price'")
        if margin_bps is not None:
            body["margin_bps"] = _int(margin_bps, "margin_bps")
        if rearm_bps is not None:
            body["rearm_bps"] = _int(rearm_bps, "rearm_bps")
        if cooldown_s is not None:
            body["cooldown_s"] = _int(cooldown_s, "cooldown_s")
        if ttl_s is not None:
            body["ttl_s"] = _int(ttl_s, "ttl_s")
        return self._post("/watches", body)

    def watches(self) -> Dict[str, Any]:
        """This key's watches + ``latest_seq`` (stream reconciliation)."""
        return self._get("/watches")

    def delete_watch(self, client_key: str) -> Dict[str, Any]:
        """Delete a watch by its ``client_key``."""
        if not client_key or not isinstance(client_key, str):
            raise ValidationError("delete_watch() requires client_key")
        from urllib.parse import quote as _q
        return request_json(self._transport, self._timeout, self.base_url,
                            "DELETE", f"/watches/{_q(client_key, safe='')}",
                            self.api_key)

    def watch_events(self, *, since_seq: Optional[int] = None,
                     timeout: float = 60.0):
        """Yield parsed alert events from the per-key SSE stream — a
        BLOCKING generator (network). The first event is
        ``{"type": "hello", "seq": ...}`` — a hello seq LOWER than the
        last one you processed means the backend restarted (the replay
        ring is fresh): reconcile via :meth:`watches`. Delivery is
        AT-LEAST-ONCE — de-duplicate by ``seq``.

            for ev in client.watch_events(since_seq=last):
                if ev["type"] == "fired":
                    crank(ev)   # numbers only — re-quote NOW

        :param since_seq: replay events after this seq first
        :param timeout: per-read socket timeout; the server keepalives
            every ~15s, so a quiet-but-alive stream never trips it —
            a dead connection raises :class:`NetworkError` within it.
        """
        if not self.api_key:
            raise ValidationError(
                "watch_events() requires api_key (watches are per-key)")
        import urllib.request as _rq
        qs = (f"?since_seq={_int(since_seq, 'since_seq')}"
              if since_seq is not None else "")
        req = _rq.Request(
            f"{self.base_url}/watches/stream{qs}",
            headers={"X-API-Key": self.api_key,
                     "Accept": "text/event-stream"})
        try:
            resp = _rq.urlopen(req, timeout=timeout)
        except Exception as cause:
            raise NetworkError(
                f"request to /watches/stream failed: {cause}") from cause
        try:
            for event in _parse_sse_lines(resp):
                yield event
        except Exception as cause:
            raise NetworkError(
                f"watch stream dropped: {cause}") from cause
        finally:
            try:
                resp.close()
            except Exception:                                # noqa: BLE001
                pass

    def watch_stream_url(self, *, since_seq: Optional[int] = None) -> str:
        """Stream URL for SSE clients that cannot set headers (the key
        rides ``?key=`` — prefer :meth:`watch_events`; only use this
        where the URL won't be logged)."""
        if not self.api_key:
            raise ValidationError("watch_stream_url() requires api_key")
        url = f"{self.base_url}/watches/stream?key={self.api_key}"
        if since_seq is not None:
            url += f"&since_seq={_int(since_seq, 'since_seq')}"
        return url

    # ── internals ────────────────────────────────────────────────────

    def _quote(self, body: Dict[str, Any],
               sender_override: Optional[str]) -> Dict[str, Any]:
        sender = sender_override if sender_override is not None else self.sender
        if sender:
            body["sender"] = sender
        return self._post("/quote", body)

    def _post(self, path: str, body: Any) -> Any:
        return request_json(self._transport, self._timeout, self.base_url,
                            "POST", path, self.api_key, json_body=body)

    def _get(self, path: str, params: Optional[Mapping[str, Any]] = None) -> Any:
        query = _query(params)
        return request_json(self._transport, self._timeout, self.base_url,
                            "GET", f"{path}?{query}" if query else path,
                            self.api_key)


def _query(params: Optional[Mapping[str, Any]]) -> str:
    if not params:
        return ""
    pairs = []
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        pairs.append((k, str(v)))
    return urlencode(pairs)


def _addr(v: Any, name: str) -> str:
    if not isinstance(v, str) or len(v) != 58:
        raise ValidationError(f"{name} must be a 58-char Algorand address")
    return v


def _fn(v: Any, name: str) -> Any:
    if not callable(v):
        raise ValidationError(
            f"{name} must be a callable — the SDK never signs or submits "
            f"itself (non-custodial); you provide those")
    return v


def _inputs(inputs: Any) -> List[Dict[str, int]]:
    if not isinstance(inputs, (list, tuple)) or not 1 <= len(inputs) <= 4:
        raise ValidationError("inputs must be 1-4 {'asset_id': int, 'amount'?: int} entries")
    out = []
    for i, e in enumerate(inputs):
        if not isinstance(e, Mapping):
            raise ValidationError("inputs must be 1-4 {'asset_id': int, 'amount'?: int} entries")
        entry = {"asset_id": _int(e.get("asset_id"), f"inputs[{i}].asset_id")}
        # amount omitted on a single input = exact-out solves the minimum
        if e.get("amount") is not None:
            entry["amount"] = _int(e.get("amount"), f"inputs[{i}].amount")
        out.append(entry)
    return out


def _ids(ids: Any) -> str:
    arr = list(ids) if isinstance(ids, (list, tuple)) else [ids]
    if not 1 <= len(arr) <= 100:
        raise ValidationError("ids must be 1-100 asset ids")
    return ",".join(str(_int(v, f"ids[{i}]")) for i, v in enumerate(arr))


def _groups_result(raw: Mapping[str, Any]) -> Dict[str, Any]:
    groups = [{
        "purpose": g.get("purpose"),
        "txns_b64": [t.get("txn_b64") for t in (g.get("txns") or [])],
    } for g in (raw.get("groups") or [])]
    atomic = raw.get("atomic")
    if atomic is None:
        atomic = len(groups) == 1
    return {"mode": raw.get("mode"), "atomic": atomic, "groups": groups,
            "raw": dict(raw)}


def _bps(v: Any) -> int:
    n = _int(v, "slippage_bps")
    if not 1 <= n <= 5000:
        raise ValidationError(f"slippage_bps must be 1-5000, got {n}")
    return n


def _hops(v: Any) -> int:
    n = _int(v, "max_hops")
    if not 1 <= n <= 4:
        raise ValidationError(f"max_hops must be 1-4, got {n}")
    return n


def _legs(v: Any) -> int:
    n = _int(v, "max_legs")
    if not 1 <= n <= 16:
        raise ValidationError(f"max_legs must be 1-16, got {n}")
    return n


def _parse_sse_lines(lines: Any):
    """Parse an iterable of SSE lines (bytes or str) into JSON events.
    Frames are blank-line delimited; only ``data:`` lines matter
    (``event:``/``id:`` fields and ``:`` keepalive comments are
    skipped). Unparsable frames are dropped, never raised."""
    import json as _json
    data: List[str] = []
    for raw in lines:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) \
            else str(raw)
        line = line.rstrip("\r\n")
        if line == "":
            if data:
                try:
                    yield _json.loads("\n".join(data))
                except ValueError:
                    pass
                data = []
            continue
        if line.startswith("data: "):
            data.append(line[6:])
        elif line.startswith("data:"):
            data.append(line[5:])


def _int(v: Any, name: str) -> int:
    # Strict on purpose: 0 is ALGO's asset id, so a sloppy falsy value
    # (None, "", False, 0.0) must never silently become "swap ALGO".
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValidationError(f"{name} is required and must be an integer (base units)")
    if v < 0 or v > _MAX_SAFE_INT:
        raise ValidationError(
            f"{name} must be a non-negative safe integer (base units), got {v!r} "
            f"(max {_MAX_SAFE_INT} base units)")
    return v
