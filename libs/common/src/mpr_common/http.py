"""HTTP helpers: a generic client name, timeouts, and retries with backoff on transient errors."""

from __future__ import annotations

from email.utils import parsedate_to_datetime

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from mpr_common.settings import Settings

RETRY_STATUS = {429, 500, 502, 503, 504}


class RetryableStatusError(Exception):
    def __init__(self, response: httpx.Response) -> None:
        super().__init__(f"HTTP {response.status_code} for {response.request.url}")
        self.response = response


RETRYABLE = (httpx.TransportError, RetryableStatusError)

with_retries = retry(
    retry=retry_if_exception_type(RETRYABLE),
    wait=wait_exponential_jitter(multiplier=2, max=60),
    stop=stop_after_attempt(5),
    reraise=True,
)


def make_client(settings: Settings) -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": settings.http_user_agent},
        timeout=httpx.Timeout(120.0, connect=30.0),
        follow_redirects=True,
    )


def check_status(response: httpx.Response) -> httpx.Response:
    if response.status_code in RETRY_STATUS:
        raise RetryableStatusError(response)
    response.raise_for_status()
    return response


@with_retries
def get(client: httpx.Client, url: str, **kwargs: object) -> httpx.Response:
    return check_status(client.get(url, **kwargs))  # type: ignore[arg-type]


@with_retries
def last_modified(client: httpx.Client, url: str) -> str | None:
    """Return the Last-Modified header of a URL as YYYY-MM-DD, using a one-byte ranged GET."""
    with client.stream("GET", url, headers={"Range": "bytes=0-0"}) as resp:
        if resp.status_code in RETRY_STATUS:
            raise RetryableStatusError(resp)
        if resp.status_code not in (200, 206):
            resp.raise_for_status()
        value = resp.headers.get("last-modified")
    if not value:
        return None
    return parsedate_to_datetime(value).date().isoformat()
