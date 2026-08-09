"""HOGSWAP v1 SDK — amount helpers.

The API speaks in BASE UNITS (integer µ-units): 1 ALGO = 1_000_000
base units, 1 USDC = 1_000_000 base units, etc. Each asset's
``decimals`` comes from ``client.assets()`` / ``client.asset(id)``.
These helpers convert between human amounts and base units without
floating-point drift (``decimal.Decimal`` under the hood).
"""

from __future__ import annotations

import re
from decimal import Decimal, localcontext
from typing import Union

_AMOUNT_RE = re.compile(r"^\d+(\.\d+)?$")


def _check_decimals(decimals: int) -> int:
    if isinstance(decimals, bool) or not isinstance(decimals, int) or decimals < 0:
        raise ValueError(f"invalid decimals: {decimals!r}")
    return decimals


def to_base_units(amount: Union[str, int, float, Decimal], decimals: int) -> int:
    """``"1.5"`` ALGO → ``1500000``. Accepts a string, int, float, or
    Decimal; returns an int. Raises ``ValueError`` on more decimal
    places than the asset supports, negatives, and junk.

    :param amount: human-readable amount, e.g. ``"12.34"``
    :param decimals: the asset's decimals (from ``/assets``)
    :returns: integer base units
    """
    _check_decimals(decimals)
    if isinstance(amount, bool) or not isinstance(amount, (str, int, float, Decimal)):
        raise ValueError(f"invalid amount: {amount!r}")
    s = str(amount).strip()
    if not _AMOUNT_RE.match(s):
        raise ValueError(f"invalid amount: {amount!r}")
    frac = s.partition(".")[2]
    if len(frac) > decimals:
        raise ValueError(
            f"amount {s} has {len(frac)} decimal places; asset supports {decimals}"
        )
    with localcontext() as ctx:
        ctx.prec = len(s) + decimals + 5
        return int(Decimal(s).scaleb(decimals))


def from_base_units(base_units: Union[int, str], decimals: int) -> str:
    """``1500000`` → ``"1.5"`` (with the asset's decimals). Accepts an
    int or a numeric string; returns a trimmed decimal string.

    :param base_units: integer base units
    :param decimals: the asset's decimals
    :returns: human-readable amount
    """
    _check_decimals(decimals)
    if isinstance(base_units, bool):
        raise ValueError(f"invalid base_units: {base_units!r}")
    if isinstance(base_units, int):
        v = base_units
    elif isinstance(base_units, str):
        v = int(base_units.strip(), 10)
    elif isinstance(base_units, float):
        if not base_units.is_integer():
            raise ValueError(f"invalid base_units: {base_units!r}")
        v = int(base_units)
    else:
        raise ValueError(f"invalid base_units: {base_units!r}")
    neg = v < 0
    if neg:
        v = -v
    s = str(v).rjust(decimals + 1, "0")
    whole = s[: len(s) - decimals] if decimals else s
    frac = s[len(s) - decimals:].rstrip("0") if decimals else ""
    return ("-" if neg else "") + (f"{whole}.{frac}" if frac else whole)
