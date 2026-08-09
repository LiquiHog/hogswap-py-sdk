# Examples

## Quote (read-only, no wallet needed)

```
pip install hogswap-py-sdk
python examples/quote.py
```

Quotes 10 ALGO → USDC against the live API and prints the expected
delivery, the on-chain floor, the route, and the network fee. Nothing
is signed, nothing is broadcast.

## The full x402 loop (`pay_x402.py`)

Self-issues an API key by signing a challenge locally, then tops up
credits paying with ALGO — offer → build → sign → submit → credits
land.

**This one broadcasts real mainnet transactions** when run with a
funded account — read it before running it. It needs the optional
signing extra and two environment variables:

```
pip install hogswap-py-sdk[signing]
HOGSWAP_MNEMONIC="25 words …" python examples/pay_x402.py
```

`ALGOD_URL` overrides the algod node (default: a public mainnet node).
The mnemonic is read only from your environment, used only inside
`account_signer` (the SDK's single, explicit key opt-in), and never
sent anywhere.
