"""Official Python SDK for the HOGSWAP v1 router API.

One call to quote the best route across every integrated Algorand DEX,
one call to get unsigned transactions your user's wallet signs. The
API never touches keys and never broadcasts — your app stays in full
control. Zero runtime dependencies (stdlib only).

    from hogswap import HogswapClient

    client = HogswapClient()
    quote = client.swap_quote(asset_in=0, asset_out=31566704,
                              amount_in=10_000_000)

Async, same surface::

    from hogswap import AsyncHogswapClient

    client = AsyncHogswapClient()
    quote = await client.swap_quote(asset_in=0, asset_out=31566704,
                                    amount_in=10_000_000)
"""

from ._version import __version__
from .aio import AsyncHogswapClient
from .amounts import from_base_units, to_base_units
from .client import HogswapClient
from .constants import ALGO, DEFAULT_BASE_URL, LIMITS, USDC
from .errors import (
    ApiError,
    ExecuteBudgetError,
    HogswapError,
    NetworkError,
    NoRouteError,
    NotFoundError,
    PaymentRequiredError,
    QuoteExpiredError,
    RateLimitError,
    ValidationError,
    MissingOptInError,
)
from .signing import account_signer

__all__ = [
    "__version__",
    # clients
    "HogswapClient",
    "AsyncHogswapClient",
    # constants
    "DEFAULT_BASE_URL",
    "ALGO",
    "USDC",
    "LIMITS",
    # amount helpers
    "to_base_units",
    "from_base_units",
    # optional signing helper (lazy py-algorand-sdk import)
    "account_signer",
    # errors
    "HogswapError",
    "NetworkError",
    "RateLimitError",
    "NotFoundError",
    "QuoteExpiredError",
    "ExecuteBudgetError",
    "PaymentRequiredError",
    "ValidationError",
    "MissingOptInError",
    "NoRouteError",
    "ApiError",
]
