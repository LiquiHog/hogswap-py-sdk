"""HOGSWAP v1 SDK — OPTIONAL local signing helper.

The SDK core is strictly non-custodial and never sees a private key.
This module is the one explicit opt-in: :func:`account_signer` builds a
``sign`` callable (for :meth:`~hogswap.HogswapClient.pay_invoice` /
:meth:`~hogswap.HogswapClient.topup_with_assets`, or for signing an
:meth:`~hogswap.HogswapClient.execute` group yourself) from a private
key YOU manage. It lazily imports ``py-algorand-sdk`` — the core package
stays zero-dependency; install the extra only if you want this::

    pip install hogswap-py-sdk[signing]   # or: pip install py-algorand-sdk

Never pass a mnemonic or private key to any other SDK method.
"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence


def account_signer(private_key: str) -> Callable[[Sequence[str], Optional[str]], List[str]]:
    """Build a ``sign(txns_b64, purpose)`` callable that signs each
    base64 msgpack UNSIGNED transaction with ``private_key`` and
    returns the signed transactions as base64 strings (ready for
    ``algod.send_raw_transaction(base64.b64decode(...))`` — concatenate
    a group's decoded blobs before submitting).

    :param private_key: a py-algorand-sdk base64 private key (e.g. from
        ``algosdk.mnemonic.to_private_key(...)``). Keys stay in YOUR
        process; the SDK core never receives them.
    :raises RuntimeError: if the optional ``py-algorand-sdk`` dependency is
        not installed.
    """
    try:
        from algosdk import encoding
    except ImportError as e:
        raise RuntimeError(
            "account_signer() needs the optional py-algorand-sdk dependency — "
            "run: pip install py-algorand-sdk (or pip install hogswap-py-sdk[signing])"
        ) from e

    def sign(txns_b64: Sequence[str], purpose: Optional[str] = None) -> List[str]:
        signed = []
        for b64 in txns_b64:
            txn = encoding.msgpack_decode(b64)
            signed.append(encoding.msgpack_encode(txn.sign(private_key)))
        return signed

    return sign
