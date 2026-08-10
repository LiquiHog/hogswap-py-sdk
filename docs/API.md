# HOGSWAP v1 API reference

Base URL: `https://hogswap-v1.liquihog.dev`

All requests/responses are JSON. Every amount is an **integer in base
units** (µ-units): 1 ALGO = 1,000,000; each ASA's `decimals` comes from
`GET /assets`. Asset id `0` is ALGO.

> **Precision note:** amounts travel as JSON numbers. Python's `json`
> parses integers exactly at any size, so responses are safe here —
> but the wire format is shared with JavaScript consumers, whose
> `JSON.parse` loses precision above 2^53−1 base units (~9.0e15,
> possible only for extreme-supply ASAs). This SDK therefore rejects
> request amounts above 2^53−1, matching the API contract.

Limits (see README): 30 quotes/10s/IP · 4 concurrent/IP · 5 builds per
quote · quotes expire ~30s · data endpoints edge-cached ~5s.

---

## POST /quote

One endpoint, several modes. Common optional fields for every mode:

| field | type | default | notes |
|---|---|---|---|
| `sender` | string | — | wallet that will sign; prices its HOG fee discount exactly. Recommended whenever a wallet is connected. |
| `slippage_bps` | int | 50 (100 LP) | tolerance in basis points, 1-5000 |
| `max_hops` | int | 3 | 1-4 intermediate assets — SWAP-family modes only; LP modes route their conversion legs with a fixed internal depth and ignore this field |
| `max_legs` | int | — | caller-capped route complexity (1-16): bound the TOTAL leg count, parallel pool splits included (`max_hops` bounds DEPTH only). For callers that replay the session under their own resource budget (contract vaults, composed groups). The planner re-solves to fit — slightly worse price at size; 404 when nothing fits. Plain forward SWAP only (422 with exact-out/multi-input/basket/cover_algo_fee/LP). |

### Swap (default mode) — `swap_quote`

```json
{ "asset_in": 0, "asset_out": 31566704, "amount_in": 10000000 }
```

Optional `cover_algo_fee: true` — delivers an ALGO rebate covering the
group's network fees alongside the output (some routes can't support
it; you'll get HTTP 422 with a reason).

### Exact output — `exact_out_quote`

```json
{ "asset_in": 0, "asset_out": 31566704, "amount_out": 10000000 }
```

Finds the minimum input whose on-chain floor covers `amount_out`.
Response `amount_in` = required input; the floor equals your target.

### Multi-input (2-4 assets → one) — `multi_input_quote`

```json
{ "inputs": [ { "asset_id": 31566704, "amount": 3000000 },
              { "asset_id": 312769,   "amount": 3000000 } ],
  "asset_out": 0 }
```

One atomic session, one aggregate floor on the output.

### Basket (one input → primary + up to 3 exact side outputs) — `basket_quote`

```json
{ "asset_in": 31566704, "amount_in": 10000000, "asset_out": 0,
  "extra_outputs": [ { "asset_id": 312769, "amount": 2000000 } ] }
```

Each secondary is delivered at least at its target (fee-free); the
primary receives the remainder with the usual slippage floor.

### LP mint — `lp_mint_quote`

```json
{ "mode": "LP_MINT", "pool_app_id": 3544791001, "tier_index": 1,
  "amount_a": 5000000 }
```

Deposit shapes: single-sided (`amount_a` or `amount_b`), custom two-sided
(both), third-asset (`external_inputs`: 1-2 entries in ANY asset — the
router converts cross-DEX to the tier ratio), or mixed (pool asset +
external). Response includes an `lp` object (`expected_lp_out`,
`lp_asset_id`, `requires_multi_deposit`, …). The wallet must be opted
into the LP asset before executing.

### LP redeem — `lp_redeem_quote`

```json
{ "mode": "LP_REDEEM", "pool_app_id": 3544791001, "tier_index": 1,
  "lp_amount": 1000000, "target_asset": 0 }
```

`target_asset` may be a pool asset or any other asset (converted).

### Quote response (all modes)

| field | meaning |
|---|---|
| `quote_id` | pass to `/execute`; expires ~30s |
| `expected_out` | delivered amount, routing fee included |
| `expected_out_robust` | conservative estimate under pool drift |
| `min_out_at_slippage` | the on-chain floor; below it the group reverts |
| `legs[]` | route: `{pool_id, dex_kind, dex_name, asset_in, asset_out, planned_in, planned_out}` |
| `network_fee_microalgo` | total group fees the signer pays |
| `path_breakdown[]` | per-path input/output split |
| `lp` | LP modes only (see above) |

Errors: `404` no route / target unachievable · `400/422` invalid
request (detail says why) · `429` rate limited.

---

## POST /execute — `execute`

```json
{ "quote_id": "…", "user_address": "WALLET…" }
```

Returns `unsigned_group`: an array of `{ txn_b64, description }` —
base64 msgpack **unsigned** transactions in group order, built against
current chain state. Sign all of them with the user's wallet (decode
each with `algosdk.encoding.msgpack_decode`) and submit the group to
any algod node. The response also carries `group_id_b64`, `n_outers`,
`fee_microalgo`. The SDK unwraps this to
`{"txns_b64": [...], "group_id": ..., "raw": {...}}`.

Call execute right before prompting the wallet. Errors: `404` quote
expired/unknown · `429` build budget spent (5 per quote) · `422/502`
route no longer buildable (get a fresh quote).

**Safety model:** the group is atomic; the on-chain minimum from your
quote is enforced by the router contract; the API never sees keys and
never broadcasts. Wallets should verify every transaction's sender is
the connected account (they all are).

---

## Market data (GET, edge-cached ~5s)

| endpoint | SDK method | returns |
|---|---|---|
| `/health` | `health()` | service status, uptime |
| `/assets?limit&cursor&q` | `assets(...)` | tradable assets with names, decimals, prices |
| `/assets/{id}` | `asset(id)` | one asset |
| `/assets/{id}/pools?kind&min_tvl_algo_micro` | `asset_pools(id, ...)` | pools trading the asset, TVL-sorted |
| `/pools` | `pools(...)` | pools across every DEX |
| `/pools/{id}` | `pool(id)` | one pool |
| `/stamm/pools` | `stamm_pools()` | STAMM pools with per-tier state (LP flows) |
| `/lp/{id}?amount` | `lp(id, amount=None)` | value an LP position: issuing pool/tier, per-whole-token backing, USD value, redeemable underlyings |
| `/pairs/{a}/{b}` | `pair(a, b)` | pair view between two assets |
| `/price/{id}` | `price(id)` | `price_algo_micro`, `price_usd_micro`, `price_confidence_bps` |
| `/prices/anchors` | `price_anchors()` | the pricing engine's anchor assets |
| `/staking-assets` | `staking_assets()` | liquid-staking tokens with redemption rates |
| `/tvl` | `tvl()` | protocol-wide TVL |
| `/stream/blocks` | — (any SSE client) | Server-Sent Events: per-block reserve updates |

Prices: `price_algo_micro` = µALGO per whole unit; `price_usd_micro` =
µUSD per whole unit; `price_confidence_bps` 0-10000, higher = more
reliable.

## Batch lookups

| Endpoint | SDK method | Notes |
|---|---|---|
| `GET /assets?ids=1,2` | `assets(ids=[...])` | up to 100 ids, order-preserving, unknown ids omitted |
| `GET /prices?ids=1,2` | `prices([...])` | batch price lookup |
| `GET /tvl/assets?ids=1,2` | `assets_tvl([...])` | per-asset TVL summaries |

## x402 — paid tier + universal payment rail

Free anonymous quotes never change. Presenting an `X-API-Key`
(`api_key` client option) opts into the credit tier; out of credits,
the API answers **HTTP 402** whose body is an x402 offer — the SDK
raises `PaymentRequiredError` with the offer attached.

| Endpoint | SDK method | Notes |
|---|---|---|
| `POST /credits/register` | `register(address=...)` | challenge to sign — zero-human key issuance |
| `POST /credits/register/verify` | `register_verify(...)` | returns `api_key` ONCE |
| `GET /credits/balance` | `credit_balance()` | balance + per-endpoint weights |
| `POST /credits/topup` | `credit_offer(usdc_micro=...)` | returns the 402 offer (`accepts`, `nonce`, `credits_granted`) |
| `POST /credits/topup/build` | `topup_build(...)` | unsigned groups paying a pending top-up with any 1-4 assets |
| `GET /pay/x402/assets` | `payable_assets()` | accepted payment inputs (confidence-gated) |
| `POST /pay/x402/build` | `pay_x402_build(...)` | unsigned groups paying ANY Algorand x402 invoice |

**Group semantics (both build endpoints):** the response is
`groups[]` — usually `swap` then `payment` (or a single `payment` in
`direct` mode when you already hold the demanded asset). Sign every
transaction in one pass, then **submit the groups in order**: the
swap is floor-gated on-chain at the payment amount, so the payment is
funded by construction; if the payment group somehow fails you keep
the swapped asset and can resubmit it. Overshoot above the payment
stays with the payer.

**Orchestrators:** `pay_invoice(invoice=..., user_address=...,
inputs=..., sign=..., submit=...)` and
`topup_with_assets(usdc_micro=..., ..., sign=..., submit=...)` run
build → sign → submit per group in order (top-ups also poll until
credits land, ~1 block). `sign(txns_b64, purpose)` and
`submit(signed, purpose)` are YOUR callables — the SDK is strictly
non-custodial and never sees keys; on `AsyncHogswapClient` they may
be coroutine functions. Never pass a mnemonic anywhere.

EVM-settled invoices are rejected with HTTP 400 (no bridge; Algorand
-settled x402 only).

## Watches — standing conditions + per-key SSE alerts (1.1.0)

Register a condition once, hold ONE outbound SSE connection, get
pushed an event the block it arms — stop polling. Requires an API key
(self-issue via `register`/`register_verify`); watches are **free**
and never consume credits. Quota: 1,000 active watches per key.

| Endpoint | SDK method | Notes |
|---|---|---|
| `POST /watches` | `put_watch(...)` | idempotent upsert by `client_key`; replacing resets arming |
| `GET /watches` | `watches()` | this key's watches + `latest_seq` |
| `DELETE /watches/{client_key}` | `delete_watch(client_key)` | |
| `GET /watches/stream` | `watch_events(since_seq=...)` | SSE; `?since_seq=` / `Last-Event-ID` replay |

**Kinds:** `target` (size-aware): fires when the estimated output for
`amount_in` of `asset_in`→`asset_out` — per-block analytics prices
minus a disclosed `margin_bps` haircut (default 30) — crosses
`min_out`. `price` (advisory): fires when the asset's µUSD price
crosses `threshold_usd_micro` in direction `op` (`gte`/`lte`).

**Arming:** edge-triggered one-shot; re-arms only after a `rearm_bps`
retreat (default 25) AND `cooldown_s` elapsed (default 0). `ttl_s`
(default 86400, 60–604800) auto-expires the watch — refresh by
re-upserting.

**Stream semantics:** events carry per-key `seq` numbers; every
stream opens with `{"type": "hello", "seq": ...}` — a hello seq LOWER
than the last one you processed means the backend restarted (the
in-memory replay ring is fresh): reconcile via `GET /watches`.
Keepalive comment every ~15s. Delivery is AT-LEAST-ONCE —
de-duplicate by `seq`.

**Events are hints.** `{"type": "fired", "client_key", "kind",
"round", "observed": {...}}` carries numbers only — no quote is run
or attached. Re-quote at fire time (*quote late, crank now*);
delivery is still gated by your quote's on-chain floor.
