"""HOGSWAP v1 SDK — typed errors.

Every non-2xx API response is raised as one of these, so callers can
branch on ``isinstance`` instead of parsing strings::

    try:
        client.swap_quote(...)
    except RateLimitError as e:
        retry_later(e.retry_after_seconds)
    except ValidationError as e:
        show_message(e.detail)
"""

from __future__ import annotations

from typing import Any, Optional


class HogswapError(Exception):
    """Base class for every error this SDK raises."""

    def __init__(self, message: str, *, status: int = 0, detail: Any = None,
                 code: Optional[str] = None,
                 assets: Optional[list] = None) -> None:
        super().__init__(message)
        #: HTTP status code (0 for network-level failures).
        self.status = status
        #: The API's ``detail`` payload — a human-readable sentence.
        self.detail = detail
        #: Stable machine code from the API's ``error`` field, when
        #: present (e.g. ``"missing_opt_in"``). Branch on this rather
        #: than on ``detail``, whose wording may change. ``None`` on
        #: responses that predate it.
        self.code = code
        #: Asset ids the error refers to, when the API supplies them.
        self.assets = assets


class NetworkError(HogswapError):
    """The request never reached the API (offline, DNS, timeout)."""


class RateLimitError(HogswapError):
    """HTTP 429 — either the 30-quotes-per-10s edge limit or the
    4-concurrent-requests-per-IP guard. Back off and retry."""

    def __init__(self, message: str, *, retry_after_seconds: Optional[float] = None,
                 **kw: Any) -> None:
        super().__init__(message, **kw)
        #: Wait before retrying: the response's Retry-After header when
        #: present, else the ~10s block window.
        self.retry_after_seconds: float = 10 if retry_after_seconds is None else retry_after_seconds


class NotFoundError(HogswapError):
    """HTTP 404 on a market-data endpoint — unknown asset/pool/pair."""


class QuoteExpiredError(HogswapError):
    """The quote_id passed to /execute was not found — quotes expire
    ~30s after issue. Request a fresh quote and retry."""


class ExecuteBudgetError(HogswapError):
    """The quote_id exhausted its build budget (5 /execute calls per
    quote). Request a fresh quote."""


class PaymentRequiredError(HogswapError):
    """HTTP 402 — payment required. The body IS the x402 offer: an
    ``accepts`` list of payment options (plus ``nonce`` /
    ``credits_granted`` on credit top-ups). Not a dead end — pay any
    entry with ``client.pay_invoice(...)`` or top up credits with
    ``client.topup_with_assets(...)``, then retry."""

    def __init__(self, message: str, *, offer: Any = None, **kw: Any) -> None:
        super().__init__(message, **kw)
        #: The x402 offer body (``x402_version``, ``accepts``, ...).
        self.offer = offer


class ValidationError(HogswapError):
    """HTTP 400/422 — the request shape or values were rejected."""


class MissingOptInError(ValidationError):
    """HTTP 422 with ``error: "missing_opt_in"`` — the signer has not
    opted into one or more OUTPUT assets, so the group cannot be built.
    The ids are on ``.assets``; opt in, then request a fresh quote.

    Subclasses :class:`ValidationError` so existing
    ``except ValidationError`` keeps working unchanged.
    """


class NoRouteError(HogswapError):
    """No viable route / target not achievable (HTTP 404 on quotes)."""


class ApiError(HogswapError):
    """Anything else the API refused (5xx, unexpected statuses)."""
