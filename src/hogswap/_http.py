"""HOGSWAP v1 SDK — shared HTTP core.

Sync ``urllib.request`` transport + response/error mapping, used by
both ``HogswapClient`` and (via threads) ``AsyncHogswapClient``. Zero
dependencies by design.

A *transport* is any callable
``(url, method, headers, body, timeout) -> TransportResponse`` —
inject one via ``HogswapClient(transport=...)`` for tests or proxies.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from http.client import responses as _HTTP_REASONS
from typing import Any, Callable, Mapping, Optional

from ._version import __version__
from .errors import (
    ApiError,
    ExecuteBudgetError,
    NetworkError,
    NoRouteError,
    NotFoundError,
    PaymentRequiredError,
    QuoteExpiredError,
    RateLimitError,
    ValidationError,
    MissingOptInError,
)

_USER_AGENT = f"hogswap-py-sdk/{__version__}"


class TransportResponse:
    """What a transport returns: HTTP status, headers, raw body bytes."""

    __slots__ = ("status", "body", "_headers")

    def __init__(self, status: int, headers: Optional[Mapping[str, str]] = None,
                 body: bytes = b"") -> None:
        self.status = int(status)
        self.body = body
        self._headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}

    def header(self, name: str) -> Optional[str]:
        """Case-insensitive header lookup."""
        return self._headers.get(name.lower())


Transport = Callable[[str, str, Mapping[str, str], Optional[bytes], float],
                     TransportResponse]


def default_transport(url: str, method: str, headers: Mapping[str, str],
                      body: Optional[bytes], timeout: float) -> TransportResponse:
    """The stdlib transport. Non-2xx statuses come back as a normal
    ``TransportResponse`` (the error mapping happens in ``request_json``);
    only transport-level failures (DNS, refused, timeout) raise."""
    req = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return TransportResponse(res.status, dict(res.headers), res.read())
    except urllib.error.HTTPError as e:
        try:
            data = e.read()
        except Exception:
            data = b""
        return TransportResponse(e.code, dict(e.headers or {}), data)


def request_json(transport: Transport, timeout: float, base_url: str, method: str,
                 path: str, api_key: Optional[str] = None,
                 json_body: Any = None) -> Any:
    """Perform one API call and return the parsed JSON payload, or raise
    the mapped typed error. ``path`` includes any query string."""
    headers = {"Accept": "application/json", "User-Agent": _USER_AGENT}
    body: Optional[bytes] = None
    if json_body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(json_body).encode("utf-8")
    if api_key:
        headers["X-API-Key"] = api_key

    try:
        res = transport(f"{base_url}{path}", method, headers, body, timeout)
    except Exception as cause:
        raise NetworkError(f"request to {path} failed: {cause}") from cause

    payload: Any = None
    if res.body:
        try:
            payload = json.loads(res.body.decode("utf-8"))
        except Exception:
            payload = None  # non-JSON body
    if 200 <= res.status < 300:
        return payload

    detail = payload
    if isinstance(payload, dict) and payload.get("detail") is not None:
        detail = payload["detail"]
    if isinstance(detail, str):
        msg = detail
    elif detail is not None:
        msg = json.dumps(detail)
    else:
        msg = _HTTP_REASONS.get(res.status, f"HTTP {res.status}")

    # Machine-readable siblings the API adds next to `detail`
    # (2026-08-10). Absent on older responses -> None.
    code = payload.get("error") if isinstance(payload, dict) else None
    assets = payload.get("assets") if isinstance(payload, dict) else None
    status = res.status
    kw = {"status": res.status, "detail": detail, "code": code,
          "assets": assets}
    if status == 402:
        # The body IS the x402 offer — carry it whole so callers can
        # pay it (pay_invoice / topup_with_assets) and retry.
        raise PaymentRequiredError(msg, offer=payload, **kw)
    is_execute = path.startswith("/execute")
    is_quote = path.startswith("/quote")
    if status == 429:
        retry_after: Optional[float] = None
        header = res.header("retry-after")
        if header is not None:
            try:
                value = float(header)
            except ValueError:
                value = 0.0
            if value > 0:
                retry_after = value
        if is_execute and "budget" in msg.lower():
            raise ExecuteBudgetError(msg, **kw)
        raise RateLimitError(msg, retry_after_seconds=retry_after, **kw)
    if status == 404:
        # 404 means three different things depending on the endpoint.
        if is_execute:
            raise QuoteExpiredError(msg, **kw)
        if is_quote:
            raise NoRouteError(msg, **kw)
        raise NotFoundError(msg, **kw)  # unknown asset/pool/pair
    if status in (400, 422):
        if code == "missing_opt_in":
            raise MissingOptInError(msg, **kw)
        raise ValidationError(msg, **kw)
    raise ApiError(msg, **kw)
