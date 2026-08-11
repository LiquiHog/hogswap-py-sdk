"""SDK unit tests — pure functions + client wiring via a stub transport.

No network. Run:  python -m unittest discover -s tests -v

Mirrors the JS SDK's test/sdk.test.mjs coverage (1.1.0), plus the
Python-specific pieces: the async client and the optional
account_signer helper.
"""

from __future__ import annotations

import asyncio
import json
import sys
import unittest

from hogswap import (
    ALGO,
    USDC,
    ApiError,
    AsyncHogswapClient,
    HogswapClient,
    NetworkError,
    NoRouteError,
    NotFoundError,
    PaymentRequiredError,
    QuoteExpiredError,
    RateLimitError,
    ValidationError,
    account_signer,
    from_base_units,
    to_base_units,
)
from hogswap._http import TransportResponse
from hogswap.errors import ExecuteBudgetError

ADDR = "A" * 58
OFFER = {
    "x402_version": 1,
    "accepts": [{"scheme": "algorand-exact", "network": "algorand-mainnet",
                 "asset": 31566704, "amount": "1000000", "pay_to": "T" * 58,
                 "note": "nonce-1"}],
    "nonce": "nonce-1", "credits_granted": 1000,
}
BUILD = {
    "mode": "swap+pay", "atomic": False, "n_txns": 3,
    "groups": [
        {"purpose": "swap", "txns": [{"txn_b64": "AA"}, {"txn_b64": "BB"}]},
        {"purpose": "payment", "txns": [{"txn_b64": "CC"}]},
    ],
}


def stub_client(status, body, headers=None, async_client=False, **opts):
    """Client whose transport always answers (status, body)."""
    return seq_client([(status, body)], headers=headers,
                      async_client=async_client, **opts)


def seq_client(responses, headers=None, async_client=False, **opts):
    """Sequenced stub: each call consumes the next (status, body);
    the last one repeats. Returns (client, calls)."""
    calls = []

    def transport(url, method, hdrs, data, timeout):
        calls.append({"url": url, "method": method, "headers": dict(hdrs),
                      "body": data, "timeout": timeout})
        status, body = responses[min(len(calls) - 1, len(responses) - 1)]
        return TransportResponse(status, headers or {},
                                 json.dumps(body).encode("utf-8"))

    cls = AsyncHogswapClient if async_client else HogswapClient
    return cls(transport=transport, **opts), calls


def sent_body(call):
    return json.loads(call["body"].decode("utf-8"))


# ── amount helpers ──────────────────────────────────────────────────

class AmountHelperTests(unittest.TestCase):
    def test_to_base_units_whole_fractional_string(self):
        self.assertEqual(to_base_units("1.5", 6), 1_500_000)
        self.assertEqual(to_base_units(10, 6), 10_000_000)
        self.assertEqual(to_base_units("0.000001", 6), 1)
        self.assertEqual(to_base_units("7", 0), 7)

    def test_to_base_units_rejects_junk_and_over_precision(self):
        for bad in ["1.2345678", "abc", "-1", "1.", "", "1e6", None, True, [1]]:
            with self.assertRaises(ValueError, msg=f"should reject {bad!r}"):
                to_base_units(bad, 6)

    def test_to_base_units_is_exact_beyond_float_precision(self):
        self.assertEqual(to_base_units("92233720368547758.075807", 6),
                         92233720368547758075807)

    def test_from_base_units_round_trips_and_trims(self):
        self.assertEqual(from_base_units(1_500_000, 6), "1.5")
        self.assertEqual(from_base_units(1, 6), "0.000001")
        self.assertEqual(from_base_units(0, 6), "0")
        self.assertEqual(from_base_units(7, 0), "7")
        self.assertEqual(from_base_units(-1_500_000, 6), "-1.5")
        v = to_base_units("123.456789", 6)
        self.assertEqual(from_base_units(v, 6), "123.456789")

    def test_from_base_units_rejects_junk(self):
        for bad in ["abc", 1.5, True, None]:
            with self.assertRaises(ValueError, msg=f"should reject {bad!r}"):
                from_base_units(bad, 6)


# ── input strictness (the "" → ALGO bug class) ─────────────────────

class InputStrictnessTests(unittest.TestCase):
    def test_falsy_and_unsafe_amounts_rejected_never_coerced(self):
        client, _ = stub_client(200, {})
        for kwargs in [
            dict(asset_in="", asset_out=1, amount_in=5),
            dict(asset_in=None, asset_out=1, amount_in=5),
            dict(asset_in=True, asset_out=1, amount_in=5),
            dict(asset_in=0, asset_out=1, amount_in=2 ** 60),   # beyond 2^53-1
            dict(asset_in=0, asset_out=1, amount_in=1.5),
            dict(asset_in=0, asset_out=1, amount_in=5.0),       # floats, even integral
            dict(asset_in=0, asset_out=1, amount_in=-1),
            dict(asset_in=0, asset_out=1, amount_in="5"),       # strings never coerce
        ]:
            with self.assertRaises(ValidationError, msg=f"should reject {kwargs}"):
                client.swap_quote(**kwargs)

    def test_max_safe_int_passes_through_exactly(self):
        client, calls = stub_client(200, {})
        client.swap_quote(asset_in=0, asset_out=1, amount_in=9_007_199_254_740_991)
        self.assertEqual(sent_body(calls[0])["amount_in"], 9_007_199_254_740_991)

    def test_forward_quote_sends_amount_in_exact_out_sends_amount_out(self):
        client, calls = stub_client(200, {})
        client.swap_quote(asset_in=0, asset_out=1, amount_in=5)
        body = sent_body(calls[0])
        self.assertEqual(body["amount_in"], 5)
        self.assertNotIn("amount", body)
        self.assertNotIn("amount_out", body)
        client.exact_out_quote(asset_in=0, asset_out=1, amount_out=7)
        body = sent_body(calls[1])
        self.assertEqual(body["amount_out"], 7)
        self.assertNotIn("amount_in", body)


# ── GET query serialization ────────────────────────────────────────

class QueryStringTests(unittest.TestCase):
    def test_get_params_reach_the_url(self):
        client, calls = stub_client(200, {"assets": []})
        client.assets(limit=5, q="USDC")
        url = calls[0]["url"]
        self.assertIn("/assets?", url)
        self.assertIn("limit=5", url)
        self.assertIn("q=USDC", url)
        self.assertNotIn("cursor", url)   # None params are skipped

    def test_get_without_params_has_no_dangling_question_mark(self):
        client, calls = stub_client(200, {})
        client.tvl()
        self.assertTrue(calls[0]["url"].endswith("/tvl"))

    def test_base_url_trailing_slashes_stripped(self):
        client, calls = stub_client(200, {}, base_url="https://example.test///")
        client.health()
        self.assertEqual(calls[0]["url"], "https://example.test/health")

    def test_asset_pools_param_mapping(self):
        client, calls = stub_client(200, {})
        client.asset_pools(31566704, kind=2, min_tvl_algo_micro=10)
        url = calls[0]["url"]
        self.assertIn("/assets/31566704/pools?", url)
        self.assertIn("kind=2", url)
        self.assertIn("min_tvl_algo_micro=10", url)


# ── error mapping ──────────────────────────────────────────────────

class ErrorMappingTests(unittest.TestCase):
    def test_404_maps_by_endpoint(self):
        client, _ = stub_client(404, {"detail": "no route"})
        with self.assertRaises(NoRouteError):
            client.swap_quote(asset_in=0, asset_out=1, amount_in=5)

        client, _ = stub_client(404, {"detail": "quote_id x not found"})
        with self.assertRaises(QuoteExpiredError):
            client.execute(quote_id="x", user_address="A")

        client, _ = stub_client(404, {"detail": "asset 999 not in catalogue"})
        with self.assertRaises(NotFoundError) as cm:
            client.asset(999)
        self.assertEqual(cm.exception.status, 404)
        self.assertEqual(cm.exception.detail, "asset 999 not in catalogue")

    def test_429_carries_retry_after_header(self):
        client, _ = stub_client(429, {"detail": "rate limited"},
                                headers={"Retry-After": "7"})
        with self.assertRaises(RateLimitError) as cm:
            client.swap_quote(asset_in=0, asset_out=1, amount_in=5)
        self.assertEqual(cm.exception.retry_after_seconds, 7)

    def test_429_defaults_to_10s_without_header(self):
        client, _ = stub_client(429, {"detail": "rate limited"})
        with self.assertRaises(RateLimitError) as cm:
            client.swap_quote(asset_in=0, asset_out=1, amount_in=5)
        self.assertEqual(cm.exception.retry_after_seconds, 10)

    def test_429_on_execute_with_budget_message_is_execute_budget(self):
        client, _ = stub_client(429, {"detail": "execute budget exhausted"})
        with self.assertRaises(ExecuteBudgetError):
            client.execute(quote_id="q", user_address="A")

    def test_400_and_422_map_to_validation(self):
        for status in (400, 422):
            client, _ = stub_client(status, {"detail": "bad shape"})
            with self.assertRaises(ValidationError):
                client.health()

    def test_5xx_maps_to_api_error(self):
        client, _ = stub_client(502, {"detail": "route no longer buildable"})
        with self.assertRaises(ApiError):
            client.health()

    def test_transport_failure_maps_to_network_error(self):
        def transport(url, method, hdrs, data, timeout):
            raise OSError("connection refused")
        client = HogswapClient(transport=transport)
        with self.assertRaises(NetworkError):
            client.health()

    def test_402_raises_payment_required_carrying_the_offer(self):
        client, _ = stub_client(402, OFFER)
        with self.assertRaises(PaymentRequiredError) as cm:
            client.swap_quote(asset_in=0, asset_out=1, amount_in=5)
        self.assertEqual(cm.exception.offer["accepts"][0]["note"], "nonce-1")
        self.assertEqual(cm.exception.status, 402)


# ── slippage / hops bounds ─────────────────────────────────────────

class BoundsTests(unittest.TestCase):
    def test_slippage_and_hops_validate_client_side(self):
        client, _ = stub_client(200, {})
        base = dict(asset_in=0, asset_out=1, amount_in=5)
        for bad in [dict(slippage_bps=0), dict(slippage_bps=5001),
                    dict(slippage_bps="abc"), dict(max_hops=5), dict(max_hops=0)]:
            with self.assertRaises(ValidationError, msg=f"should reject {bad}"):
                client.swap_quote(**base, **bad)
        # Valid boundaries pass through untouched.
        ok, calls = stub_client(200, {})
        ok.swap_quote(**base, slippage_bps=5000, max_hops=4)
        body = sent_body(calls[0])
        self.assertEqual(body["slippage_bps"], 5000)
        self.assertEqual(body["max_hops"], 4)


# ── execute() fail-fast ────────────────────────────────────────────

class ExecuteTests(unittest.TestCase):
    def test_execute_rejects_missing_params_before_any_request(self):
        client, calls = stub_client(404, {"detail": "should never be reached"})
        with self.assertRaises(ValidationError):
            client.execute(quote_id="", user_address="A")
        with self.assertRaises(ValidationError):
            client.execute(quote_id="q", user_address="")
        self.assertEqual(len(calls), 0)   # nothing traveled to the server

    def test_execute_unwraps_unsigned_group(self):
        client, calls = stub_client(200, {
            "unsigned_group": [{"txn_b64": "AA", "description": "d1"},
                               {"txn_b64": "BB", "description": "d2"}],
            "group_id_b64": "GID", "fee_microalgo": 3000,
        })
        res = client.execute(quote_id="q1", user_address=ADDR)
        self.assertEqual(res["txns_b64"], ["AA", "BB"])
        self.assertEqual(res["group_id"], "GID")
        self.assertEqual(res["raw"]["fee_microalgo"], 3000)
        self.assertEqual(sent_body(calls[0]),
                         {"quote_id": "q1", "user_address": ADDR})


# ── swap() sender authority ────────────────────────────────────────

class SwapTests(unittest.TestCase):
    def test_swap_prices_quote_for_user_address_even_if_sender_passed(self):
        client, calls = seq_client([
            (200, {"quote_id": "q1"}),
            (200, {"unsigned_group": [], "group_id_b64": None}),
        ])
        client.swap(user_address="U" * 58, sender="SOMEONEELSE",
                    asset_in=0, asset_out=1, amount_in=5)
        self.assertEqual(sent_body(calls[0])["sender"], "U" * 58)

    def test_client_default_sender_attached_and_overridable(self):
        client, calls = stub_client(200, {}, sender=ADDR)
        client.swap_quote(asset_in=0, asset_out=1, amount_in=5)
        self.assertEqual(sent_body(calls[0])["sender"], ADDR)
        client.swap_quote(asset_in=0, asset_out=1, amount_in=5, sender="B" * 58)
        self.assertEqual(sent_body(calls[1])["sender"], "B" * 58)


# ── x402: credits + universal pay rail ─────────────────────────────

class X402Tests(unittest.TestCase):
    def test_credit_offer_unwraps_the_402_into_the_offer(self):
        client, calls = stub_client(402, OFFER)
        offer = client.credit_offer(usdc_micro=1_000_000)
        self.assertEqual(offer["nonce"], "nonce-1")
        self.assertEqual(sent_body(calls[0])["usdc_micro"], 1_000_000)

    def test_api_key_rides_every_request_as_x_api_key(self):
        client, calls = stub_client(200, {"balance": 7})
        client.set_api_key("hsk_test")
        client.credit_balance()
        self.assertEqual(calls[0]["headers"]["X-API-Key"], "hsk_test")
        # constructor form too
        client2, calls2 = stub_client(200, {}, api_key="hsk_ctor")
        client2.tvl()
        self.assertEqual(calls2[0]["headers"]["X-API-Key"], "hsk_ctor")

    def test_pay_x402_build_maps_snake_case_to_wire_and_unwraps_groups(self):
        client, calls = stub_client(200, BUILD)
        res = client.pay_x402_build(invoice=OFFER["accepts"][0],
                                    user_address=ADDR,
                                    inputs=[{"asset_id": 0}])
        body = sent_body(calls[0])
        self.assertEqual(body["user_address"], ADDR)
        self.assertEqual(body["inputs"], [{"asset_id": 0}])   # amount omitted
        self.assertEqual(res["mode"], "swap+pay")
        self.assertFalse(res["atomic"])
        self.assertEqual([g["purpose"] for g in res["groups"]],
                         ["swap", "payment"])
        self.assertEqual(res["groups"][0]["txns_b64"], ["AA", "BB"])

    def test_single_group_defaults_atomic_true_when_field_absent(self):
        client, _ = stub_client(200, {
            "mode": "direct",
            "groups": [{"purpose": "payment", "txns": [{"txn_b64": "CC"}]}],
        })
        res = client.pay_x402_build(invoice=OFFER["accepts"][0],
                                    user_address=ADDR,
                                    inputs=[{"asset_id": 0}])
        self.assertTrue(res["atomic"])

    def test_inputs_validate_1_to_4_entries(self):
        client, _ = stub_client(200, BUILD)
        for bad in [[], [{"asset_id": 0}] * 5, None, "x"]:
            with self.assertRaises(ValidationError, msg=f"should reject {bad!r}"):
                client.pay_x402_build(invoice=OFFER["accepts"][0],
                                      user_address=ADDR, inputs=bad)

    def test_pay_invoice_signs_and_submits_each_group_in_order(self):
        client, _ = stub_client(200, BUILD)
        order = []
        res = client.pay_invoice(
            invoice=OFFER["accepts"][0], user_address=ADDR,
            inputs=[{"asset_id": 0}],
            sign=lambda txns, purpose: order.append(f"sign:{purpose}") or txns,
            submit=lambda signed, purpose: order.append(f"submit:{purpose}") or f"tx-{purpose}",
        )
        self.assertEqual(order, ["sign:swap", "submit:swap",
                                 "sign:payment", "submit:payment"])
        self.assertEqual([r["result"] for r in res["receipts"]],
                         ["tx-swap", "tx-payment"])

    def test_pay_invoice_demands_sign_submit_callables(self):
        client, calls = stub_client(200, BUILD)
        with self.assertRaises(ValidationError):
            client.pay_invoice(invoice=OFFER["accepts"][0], user_address=ADDR,
                               inputs=[{"asset_id": 0}], sign=None, submit=None)
        self.assertEqual(len(calls), 0)

    def test_topup_build_requires_nonce(self):
        client, _ = stub_client(200, BUILD)
        with self.assertRaises(ValidationError):
            client.topup_build(nonce="", user_address=ADDR,
                               inputs=[{"asset_id": 0}])

    def test_topup_with_assets_full_flow(self):
        client, calls = seq_client([
            (200, {"balance": 0}),      # balance before
            (402, OFFER),               # offer
            (200, BUILD),               # topup build
            (200, {"balance": 1000}),   # poll: landed
        ])
        order = []
        res = client.topup_with_assets(
            usdc_micro=1_000_000, user_address=ADDR, inputs=[{"asset_id": 0}],
            sign=lambda t, p: order.append(f"sign:{p}") or t,
            submit=lambda s, p: order.append(f"submit:{p}") or p,
            poll_ms=1,
        )
        self.assertEqual(res["balance"], 1000)
        self.assertEqual(res["offer"]["nonce"], "nonce-1")
        self.assertEqual(order, ["sign:swap", "submit:swap",
                                 "sign:payment", "submit:payment"])
        self.assertTrue(calls[2]["url"].endswith("/credits/topup/build"))
        self.assertEqual(sent_body(calls[2])["nonce"], "nonce-1")

    def test_topup_with_assets_times_out_into_api_error(self):
        client, _ = seq_client([
            (200, {"balance": 5}),      # balance before
            (402, OFFER),               # offer
            (200, BUILD),               # build
            (200, {"balance": 5}),      # poll: never rises
        ])
        with self.assertRaises(ApiError) as cm:
            client.topup_with_assets(
                usdc_micro=1_000_000, user_address=ADDR,
                inputs=[{"asset_id": 0}],
                sign=lambda t, p: t, submit=lambda s, p: p,
                timeout_ms=30, poll_ms=1,
            )
        self.assertIn("credits not visible", str(cm.exception))

    def test_register_validates_address_shape(self):
        client, calls = stub_client(200, {})
        with self.assertRaises(ValidationError):
            client.register(address="tooshort")
        self.assertEqual(len(calls), 0)
        client.register(address=ADDR)
        self.assertEqual(sent_body(calls[0]), {"address": ADDR})


# ── batch lookups ──────────────────────────────────────────────────

class BatchTests(unittest.TestCase):
    def test_ids_serialize_as_comma_lists(self):
        client, calls = stub_client(200, {})
        client.prices([0, 31566704])
        self.assertRegex(calls[0]["url"], r"/prices\?ids=0(%2C|,)31566704$")
        client.assets_tvl([5])
        self.assertRegex(calls[1]["url"], r"/tvl/assets\?ids=5$")
        client.assets(ids=[1, 2, 3])
        self.assertRegex(calls[2]["url"], r"/assets\?ids=1(%2C|,)2(%2C|,)3$")

    def test_assets_ids_mode_ignores_paging_params(self):
        client, calls = stub_client(200, {})
        client.assets(ids=[7], limit=5, q="x")
        self.assertNotIn("limit", calls[0]["url"])
        self.assertNotIn("q=", calls[0]["url"])

    def test_ids_batches_reject_empty_and_over_100(self):
        client, _ = stub_client(200, {})
        with self.assertRaises(ValidationError):
            client.prices([])
        with self.assertRaises(ValidationError):
            client.prices(list(range(101)))
        with self.assertRaises(ValidationError):
            client.assets(ids=[])

    def test_single_id_is_wrapped(self):
        client, calls = stub_client(200, {})
        client.prices(5)
        self.assertTrue(calls[0]["url"].endswith("/prices?ids=5"))


# ── async client ───────────────────────────────────────────────────

class AsyncClientTests(unittest.TestCase):
    def test_async_surface_matches_sync_results(self):
        async def main():
            sclient, _ = stub_client(200, {"assets": [{"asset_id": 0}]})
            aclient, acalls = stub_client(200, {"assets": [{"asset_id": 0}]},
                                          async_client=True)
            self.assertEqual(await aclient.assets(ids=[0]),
                             sclient.assets(ids=[0]))
            self.assertTrue(acalls[0]["url"].endswith("/assets?ids=0"))
        asyncio.run(main())

    def test_async_error_mapping_propagates(self):
        async def main():
            client, _ = stub_client(404, {"detail": "no route"},
                                    async_client=True)
            with self.assertRaises(NoRouteError):
                await client.swap_quote(asset_in=0, asset_out=1, amount_in=5)
            client, _ = stub_client(402, OFFER, async_client=True)
            with self.assertRaises(PaymentRequiredError) as cm:
                await client.credit_balance()
            self.assertEqual(cm.exception.offer["nonce"], "nonce-1")
        asyncio.run(main())

    def test_async_validation_is_fail_fast(self):
        async def main():
            client, calls = stub_client(200, {}, async_client=True)
            with self.assertRaises(ValidationError):
                await client.swap_quote(asset_in="", asset_out=1, amount_in=5)
            self.assertEqual(len(calls), 0)
        asyncio.run(main())

    def test_async_pay_invoice_supports_async_callbacks_in_order(self):
        async def main():
            client, _ = stub_client(200, BUILD, async_client=True)
            order = []

            async def sign(txns, purpose):
                order.append(f"sign:{purpose}")
                return txns

            async def submit(signed, purpose):
                order.append(f"submit:{purpose}")
                return f"tx-{purpose}"

            res = await client.pay_invoice(
                invoice=OFFER["accepts"][0], user_address=ADDR,
                inputs=[{"asset_id": 0}], sign=sign, submit=submit)
            self.assertEqual(order, ["sign:swap", "submit:swap",
                                     "sign:payment", "submit:payment"])
            self.assertEqual([r["result"] for r in res["receipts"]],
                             ["tx-swap", "tx-payment"])
        asyncio.run(main())

    def test_async_topup_with_assets_full_flow(self):
        async def main():
            client, calls = seq_client([
                (200, {"balance": 0}),
                (402, OFFER),
                (200, BUILD),
                (200, {"balance": 1000}),
            ], async_client=True)
            res = await client.topup_with_assets(
                usdc_micro=1_000_000, user_address=ADDR,
                inputs=[{"asset_id": 0}],
                sign=lambda t, p: t, submit=lambda s, p: p, poll_ms=1)
            self.assertEqual(res["balance"], 1000)
            self.assertEqual(sent_body(calls[2])["nonce"], "nonce-1")
        asyncio.run(main())

    def test_async_set_api_key_rides_requests(self):
        async def main():
            client, calls = stub_client(200, {}, async_client=True)
            client.set_api_key("hsk_async")
            await client.tvl()
            self.assertEqual(calls[0]["headers"]["X-API-Key"], "hsk_async")
        asyncio.run(main())


# ── max_legs + watches (1.1.0) ─────────────────────────────────────

class MaxLegsTests(unittest.TestCase):
    def test_rides_wire_only_when_given_with_bounds(self):
        client, calls = stub_client(200, {})
        client.swap_quote(asset_in=0, asset_out=1, amount_in=5)
        self.assertNotIn("max_legs", sent_body(calls[0]))
        client.swap_quote(asset_in=0, asset_out=1, amount_in=5, max_legs=3)
        self.assertEqual(sent_body(calls[1])["max_legs"], 3)
        for bad in (0, 17, "3"):
            with self.assertRaises(ValidationError, msg=f"max_legs={bad}"):
                client.swap_quote(asset_in=0, asset_out=1, amount_in=5,
                                  max_legs=bad)


class WatchTests(unittest.TestCase):
    def test_put_watch_maps_both_kinds(self):
        client, calls = stub_client(200, {"watch": {}})
        client.put_watch(client_key="v:1", kind="target", asset_in=0,
                         asset_out=31566704, amount_in=1_000_000,
                         min_out=900_000, rearm_bps=40, cooldown_s=60)
        sent = sent_body(calls[0])
        self.assertEqual(sent["client_key"], "v:1")
        self.assertEqual(sent["min_out"], 900_000)
        self.assertEqual(sent["rearm_bps"], 40)
        self.assertEqual(sent["cooldown_s"], 60)
        self.assertNotIn("margin_bps", sent)   # server default applies
        client.put_watch(client_key="p:1", kind="price", asset_id=0,
                         op="gte", threshold_usd_micro=250_000)
        sent2 = sent_body(calls[1])
        self.assertEqual(sent2["threshold_usd_micro"], 250_000)
        self.assertEqual(sent2["op"], "gte")
        with self.assertRaises(ValidationError):
            client.put_watch(client_key="x", kind="nope")
        with self.assertRaises(ValidationError):
            client.put_watch(client_key="", kind="price", asset_id=0,
                             op="gte", threshold_usd_micro=1)

    def test_delete_watch_uses_escaped_delete(self):
        client, calls = stub_client(200, {"deleted": "a b"})
        client.delete_watch("a b")
        self.assertTrue(calls[0]["url"].endswith("/watches/a%20b"))
        self.assertEqual(calls[0]["method"], "DELETE")

    def test_watch_stream_url_needs_key_and_carries_params(self):
        client, _ = stub_client(200, {}, api_key="hsk_url")
        url = client.watch_stream_url(since_seq=7)
        self.assertIn("/watches/stream?key=hsk_url", url)
        self.assertIn("since_seq=7", url)
        bare, _ = stub_client(200, {})
        with self.assertRaises(ValidationError):
            bare.watch_stream_url()

    def test_watch_events_requires_api_key(self):
        client, _ = stub_client(200, {})
        with self.assertRaises(ValidationError):
            next(client.watch_events())

    def test_sse_parser_skips_noise_and_yields_json(self):
        from hogswap.client import _parse_sse_lines
        lines = [
            b"event: hello",
            b'data: {"type":"hello","seq":2}',
            b"",
            b": ka",
            b"",
            b"id: 3",
            b"event: watch",
            b'data: {"type":"fired",',
            b'data: "seq":3}',
            b"",
            b"data: not json",
            b"",
        ]
        events = list(_parse_sse_lines(lines))
        self.assertEqual([e["seq"] for e in events], [2, 3])
        self.assertEqual(events[1]["type"], "fired")

    def test_async_watch_wrappers(self):
        async def main():
            client, calls = stub_client(200, {"watch": {}},
                                        async_client=True)
            await client.put_watch(client_key="v:1", kind="price",
                                   asset_id=0, op="lte",
                                   threshold_usd_micro=5)
            self.assertEqual(sent_body(calls[0])["op"], "lte")
            await client.delete_watch("v:1")
            self.assertEqual(calls[1]["method"], "DELETE")
            # async watch_events surfaces the no-key error via the bridge
            with self.assertRaises(ValidationError):
                async for _ in client.watch_events():
                    break
        asyncio.run(main())


# ── optional account_signer (lazy py-algorand-sdk) ──────────────────────

try:
    import algosdk  # noqa: F401
    HAS_ALGOSDK = True
except ImportError:
    HAS_ALGOSDK = False


class AccountSignerTests(unittest.TestCase):
    @unittest.skipUnless(HAS_ALGOSDK, "py-algorand-sdk not installed")
    def test_signs_unsigned_b64_transactions(self):
        import base64
        from algosdk import account, encoding, transaction

        sk, addr = account.generate_account()
        sp = transaction.SuggestedParams(
            fee=1000, first=1, last=1000,
            gh=base64.b64encode(b"\x00" * 32).decode(), gen="mainnet-v1.0",
            flat_fee=True)
        txn = transaction.PaymentTxn(sender=addr, sp=sp, receiver=addr, amt=0)
        unsigned_b64 = encoding.msgpack_encode(txn)

        sign = account_signer(sk)
        out = sign([unsigned_b64], "swap")
        self.assertEqual(len(out), 1)
        stx = encoding.msgpack_decode(out[0])
        self.assertIsInstance(stx, transaction.SignedTransaction)
        self.assertEqual(stx.transaction.get_txid(), txn.get_txid())
        self.assertTrue(stx.signature)

    def test_missing_algosdk_raises_clear_install_hint(self):
        saved = {k: sys.modules.pop(k) for k in list(sys.modules)
                 if k == "algosdk" or k.startswith("algosdk.")}
        sys.modules["algosdk"] = None   # forces ImportError on import
        try:
            with self.assertRaises(RuntimeError) as cm:
                account_signer("not-a-real-key")
            self.assertIn("pip install py-algorand-sdk", str(cm.exception))
        finally:
            del sys.modules["algosdk"]
            sys.modules.update(saved)


if __name__ == "__main__":
    unittest.main()

class ErrorCodeTests(unittest.TestCase):
    """The API adds machine-readable siblings next to `detail`
    (2026-08-10). Every error subclass must forward them — the first
    cut broke RateLimitError and PaymentRequiredError, whose custom
    __init__ did not accept the new kwargs."""

    def test_base_error_carries_code_and_assets(self):
        from hogswap import HogswapError
        e = HogswapError("m", status=422, detail="d",
                         code="missing_opt_in", assets=[1, 2])
        self.assertEqual(e.code, "missing_opt_in")
        self.assertEqual(e.assets, [1, 2])

    def test_missing_optin_subclasses_validation_error(self):
        from hogswap import MissingOptInError, ValidationError
        e = MissingOptInError("m", status=422, code="missing_opt_in",
                              assets=[31566704])
        self.assertIsInstance(e, ValidationError)   # old catches still work
        self.assertEqual(e.assets, [31566704])

    def test_every_subclass_accepts_the_new_kwargs(self):
        import hogswap.errors as E
        kw = dict(status=429, detail="d", code="x", assets=[1])
        for cls in (E.RateLimitError, E.PaymentRequiredError, E.ApiError,
                    E.ValidationError, E.NotFoundError, E.NoRouteError,
                    E.QuoteExpiredError, E.ExecuteBudgetError,
                    E.MissingOptInError, E.NetworkError):
            with self.subTest(cls=cls.__name__):
                err = cls("m", **kw)
                self.assertEqual(err.code, "x")
                self.assertEqual(err.assets, [1])

    def test_defaults_stay_none_for_older_responses(self):
        from hogswap import ApiError
        e = ApiError("m", status=500, detail="boom")
        self.assertIsNone(e.code)
        self.assertIsNone(e.assets)

