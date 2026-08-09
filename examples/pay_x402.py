"""The complete x402 loop: self-issue an API key, then top up credits
paying with ANY asset you hold.

This example BROADCASTS REAL MAINNET TRANSACTIONS when run with a
funded account — read it, don't reflexively run it. Set:

    HOGSWAP_MNEMONIC   25-word mnemonic of the paying account
    ALGOD_URL          an algod node (default: https://mainnet-api.algonode.cloud)

Requires the optional signing extra:  pip install hogswap-py-sdk[signing] py-algorand-sdk
"""

import base64
import os

from algosdk import mnemonic, util
from algosdk.account import address_from_private_key
from algosdk.v2client.algod import AlgodClient

from hogswap import ALGO, HogswapClient, account_signer

MNEMONIC = os.environ["HOGSWAP_MNEMONIC"]
ALGOD_URL = os.environ.get("ALGOD_URL", "https://mainnet-api.algonode.cloud")

private_key = mnemonic.to_private_key(MNEMONIC)
address = address_from_private_key(private_key)

algod = AlgodClient("", ALGOD_URL)
client = HogswapClient()

# ── 1. Self-issue an API key (zero human, zero email) ────────────────
ch = client.register(address=address)
res = client.register_verify(
    address=address,
    challenge=ch["challenge"],
    # sign_bytes = the algosdk "MX"-prefixed bytes signature, base64
    signature_b64=util.sign_bytes(ch["challenge"].encode(), private_key),
)
client.set_api_key(res["api_key"])
print("api key issued:", res["api_key"][:12], "… (store it — shown ONCE)")

# ── 2. Top up credits, paying in ALGO (or any 1-4 assets you hold) ───
sign = account_signer(private_key)          # the one explicit key opt-in


def submit(signed_b64, purpose):
    """Broadcast ONE group and wait for confirmation."""
    blob = b"".join(base64.b64decode(s) for s in signed_b64)
    txid = algod.send_raw_transaction(base64.b64encode(blob).decode())
    from algosdk.transaction import wait_for_confirmation
    wait_for_confirmation(algod, txid, 4)
    print(f"  submitted {purpose}: {txid}")
    return txid


result = client.topup_with_assets(
    usdc_micro=1_000_000,                   # 1 USDC worth of credits
    user_address=address,
    inputs=[{"asset_id": ALGO}],            # exact-out solver finds min ALGO
    sign=sign,
    submit=submit,
)                                            # polls until credits land
print("credits landed — balance:", result["balance"])
