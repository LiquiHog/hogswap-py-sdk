"""HOGSWAP v1 SDK — constants."""

from __future__ import annotations

from types import MappingProxyType

#: Production API host. Override via ``HogswapClient(base_url=...)``.
DEFAULT_BASE_URL = "https://hogswap-v1.liquihog.dev"

#: ALGO's asset id on Algorand (protocol-level constant).
ALGO = 0

#: Mainnet USDC's asset id — the x402 credit tier's unit of account.
USDC = 31566704

#: Server-side limits (documented so integrators can design for them —
#: they are enforced by the API, not by this SDK):
#:
#: - ``QUOTE_RATE_LIMIT``:          30 quote requests per 10 seconds per IP.
#:                                  Exceeding it returns HTTP 429 for ~10s.
#: - ``EXECUTE_BUDGET_PER_QUOTE``:  each quote_id funds at most 5 /execute builds.
#: - ``CONCURRENT_PER_IP``:         at most 4 simultaneous quote/execute
#:                                  computations per IP; excess returns 429.
#: - ``QUOTE_TTL_SECONDS``:         a quote_id expires ~30 seconds after issue.
LIMITS = MappingProxyType({
    "QUOTE_RATE_LIMIT": MappingProxyType({"requests": 30, "window_seconds": 10}),
    "EXECUTE_BUDGET_PER_QUOTE": 5,
    "CONCURRENT_PER_IP": 4,
    "QUOTE_TTL_SECONDS": 30,
})
