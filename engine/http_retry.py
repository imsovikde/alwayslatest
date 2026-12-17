"""Shared bounded HTTP retry helper with Retry-After and exponential backoff.

Stdlib-only so both ``engine/`` and ``src/`` can share identical retry behavior
without pulling optional scraper dependencies into the freshness engine.
"""

from __future__ import annotations

import email.utils
import logging
import random
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Collection, Mapping, TypeVar

__all__ = [
    "DEFAULT_RETRY_STATUSES",
    "compute_backoff",
    "get_header_ci",
    "is_retryable_status",
    "is_transient_exception",
    "parse_retry_after",
    "retry_http",
    "retry_urlopen",
]

T = TypeVar("T")

DEFAULT_RETRY_STATUSES: tuple[int, ...] = (429, 500, 502, 503, 504)


def get_header_ci(headers: Mapping[str, Any] | None, name: str) -> str | None:
    """Case-insensitive header lookup that works on plain dicts and HTTPMessage."""
    if not headers:
        return None
    val = headers.get(name)
    if val is not None:
        return str(val)
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target and value is not None:
            return str(value)
    return None


def parse_retry_after(
    value: str | None,
    *,
    now: float | None = None,
    max_delay: float = 60.0,
) -> float | None:
    """Parse an HTTP ``Retry-After`` header (seconds or HTTP-date).

    Returns a non-negative delay in seconds bounded by ``max_delay``, or
    ``None`` when the header is missing or unparseable.
    """
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        seconds = float(raw)
        if seconds != seconds:  # NaN
            return None
        return max(0.0, min(seconds, max_delay))
    except ValueError:
        pass

    try:
        parsed = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    current = time.time() if now is None else now
    delta = parsed.timestamp() - current
    return max(0.0, min(delta, max_delay))


def compute_backoff(
    attempt: int,
    *,
    base_delay: float = 0.5,
    max_delay: float = 30.0,
    jitter: float = 0.25,
    retry_after: str | None = None,
    rand: Callable[[], float] | None = None,
) -> float:
    """Compute a bounded retry delay, honoring ``Retry-After`` when present."""
    parsed = parse_retry_after(retry_after, max_delay=max_delay)
    if parsed is not None:
        return parsed
    exponent = max(0, attempt - 1)
    delay = min(base_delay * (2**exponent), max_delay)
    if jitter > 0 and delay > 0:
        r = random.random() if rand is None else rand()
        delay = min(max_delay, delay + delay * jitter * max(0.0, min(1.0, r)))
    return max(0.0, delay)


def is_retryable_status(
    status: int,
    retry_statuses: Collection[int] = DEFAULT_RETRY_STATUSES,
) -> bool:
    """True for HTTP 429 and transient 5xx responses."""
    return status in retry_statuses or (500 <= status <= 599)


def is_transient_exception(exc: BaseException) -> bool:
    """True for transient network timeouts and connection resets."""
    if isinstance(exc, urllib.error.HTTPError):
        return is_retryable_status(exc.code)
    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionError)):
        return True
    if isinstance(exc, urllib.error.URLError):
        return True
    cls_name = type(exc).__name__.lower()
    if any(token in cls_name for token in ("timeout", "connectionerror", "chunkedencoding")):
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "timed out",
            "timeout",
            "connection reset",
            "temporarily unavailable",
            "remote end closed",
            "connection aborted",
        )
    )


def retry_http(
    fn: Callable[[], T],
    *,
    max_attempts: int = 3,
    base_delay: float = 0.5,
    max_delay: float = 30.0,
    retry_statuses: Collection[int] = DEFAULT_RETRY_STATUSES,
    sleep: Callable[[float], None] | None = None,
    rand: Callable[[], float] | None = None,
) -> T:
    """Call ``fn()`` returning a requests/curl_cffi-like response with bounded retries.

    Retries on HTTP 429, 5xx, and transient network timeouts while honoring
    ``Retry-After``. Returns the last response when retries are exhausted, or
    re-raises the final transient exception.
    """
    sleeper = time.sleep if sleep is None else sleep
    attempts = max(1, max_attempts)
    last_response: T | None = None

    for attempt in range(1, attempts + 1):
        try:
            response = fn()
        except Exception as exc:
            if attempt >= attempts or not is_transient_exception(exc):
                raise
            delay = compute_backoff(
                attempt, base_delay=base_delay, max_delay=max_delay, rand=rand
            )
            logging.debug(
                f"HTTP request transient error on attempt {attempt}/{attempts}: {exc}; "
                f"retrying in {delay:.2f}s"
            )
            sleeper(delay)
            continue

        last_response = response
        status = getattr(response, "status_code", None)
        if status is None or not is_retryable_status(status, retry_statuses) or attempt >= attempts:
            return response

        headers = getattr(response, "headers", None)
        retry_after = get_header_ci(headers, "Retry-After")
        delay = compute_backoff(
            attempt,
            base_delay=base_delay,
            max_delay=max_delay,
            retry_after=retry_after,
            rand=rand,
        )
        logging.debug(
            f"HTTP {status} on attempt {attempt}/{attempts}; retrying in {delay:.2f}s"
        )
        sleeper(delay)

    assert last_response is not None
    return last_response


def _is_github_ratelimit_403(exc: urllib.error.HTTPError) -> bool:
    if exc.code != 403:
        return False
    headers = getattr(exc, "headers", None)
    if get_header_ci(headers, "Retry-After") is not None:
        return True
    remaining = get_header_ci(headers, "X-RateLimit-Remaining")
    return remaining is not None and remaining.strip() == "0"


def retry_urlopen(
    request: urllib.request.Request | str,
    *,
    timeout: int = 30,
    max_attempts: int = 3,
    base_delay: float = 0.5,
    max_delay: float = 30.0,
    retry_statuses: Collection[int] = DEFAULT_RETRY_STATUSES,
    retry_on_github_ratelimit: bool = False,
    opener: Callable[..., Any] | None = None,
    sleep: Callable[[float], None] | None = None,
    rand: Callable[[], float] | None = None,
) -> tuple[int, Mapping[str, Any], bytes]:
    """Execute ``urllib.request.urlopen`` with bounded 429/5xx/timeout retries.

    Returns ``(status, headers, raw_body)`` on success. Re-raises the final
    ``HTTPError``, ``URLError``, or timeout/connection exception if retries are
    exhausted.
    """
    open_fn = urllib.request.urlopen if opener is None else opener
    sleeper = time.sleep if sleep is None else sleep
    attempts = max(1, max_attempts)

    for attempt in range(1, attempts + 1):
        try:
            with open_fn(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                headers = getattr(response, "headers", {}) or {}
                body = response.read()
                return status, headers, body
        except urllib.error.HTTPError as exc:
            should_retry = is_retryable_status(exc.code, retry_statuses) or (
                retry_on_github_ratelimit and _is_github_ratelimit_403(exc)
            )
            if attempt >= attempts or not should_retry:
                raise
            retry_after = get_header_ci(getattr(exc, "headers", None), "Retry-After")
            delay = compute_backoff(
                attempt,
                base_delay=base_delay,
                max_delay=max_delay,
                retry_after=retry_after,
                rand=rand,
            )
            logging.debug(
                f"urlopen HTTP {exc.code} on attempt {attempt}/{attempts}; "
                f"retrying in {delay:.2f}s"
            )
            sleeper(delay)
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
            if attempt >= attempts:
                raise
            delay = compute_backoff(
                attempt, base_delay=base_delay, max_delay=max_delay, rand=rand
            )
            logging.debug(
                f"urlopen transient error on attempt {attempt}/{attempts}: {exc}; "
                f"retrying in {delay:.2f}s"
            )
            sleeper(delay)

    raise RuntimeError("retry_urlopen exhausted without returning or raising")
