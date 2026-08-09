"""Quote ALGO -> USDC and print the route. Read-only; no keys, no signing.

Run:  python examples/quote.py
"""

from hogswap import ALGO, USDC, HogswapClient, from_base_units

client = HogswapClient()

quote = client.swap_quote(
    asset_in=ALGO,
    asset_out=USDC,
    amount_in=10_000_000,   # 10 ALGO in base units
    slippage_bps=50,        # 0.5% tolerance
)

print("expected: ", from_base_units(quote["expected_out"], 6), "USDC")
print("worst case:", from_base_units(quote["min_out_at_slippage"], 6), "USDC")
print("route:    ", " + ".join(leg["dex_name"] for leg in quote["legs"]))
print("network fee:", from_base_units(quote["network_fee_microalgo"], 6), "ALGO")

# Next step (when a wallet is connected):
#   built = client.execute(quote_id=quote["quote_id"], user_address=WALLET)
#   -> sign built["txns_b64"] with the wallet, submit to any algod node.
