# Security policy

## Reporting a vulnerability

If you find a security issue in this SDK, the HOGSWAP API, or the
router contracts, please email **liquihog@gmail.com** — ideally with
steps to reproduce. Please do not open a public issue for anything
exploitable before it has been addressed.

## Scope worth knowing

- **The SDK core never handles keys.** It requests quotes and receives
  unsigned transactions; signing happens entirely in the caller's
  wallet or code, and submission goes to whatever algod node the
  caller chooses. There is no secret material in this codebase to
  leak.
- **The one explicit opt-in** is `account_signer` in
  `hogswap/signing.py`: it takes a private key YOU manage, lazily
  imports the optional `py-algorand-sdk` package, and never sends the key
  anywhere. No other method accepts a key or mnemonic. The
  `examples/pay_x402.py` script reads a mnemonic only from an
  environment variable you set yourself.
- **The on-chain safety model** is enforced by the router contract:
  every trade group is atomic, and delivery below the quoted
  `min_out_at_slippage` reverts the whole group.
- Dependencies: none at runtime — HTTP is stdlib `urllib` only.
