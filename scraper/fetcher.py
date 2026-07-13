"""
scraper/fetcher.py
------------------
Low-level HTTP layer.  Handles retries, back-off, and raw HTML retrieval.
All higher-level modules receive a PageFetcher instance rather than making
requests directly, which keeps networking logic centralised.
"""

import time
import logging
from typing import Optional
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class FetchResult:
    """
    Value object returned by :meth:`PageFetcher.fetch`.

    Attributes
    ----------
    url:
        The final URL after any redirects.
    status_code:
        HTTP status code (0 if a network-level error occurred).
    html:
        Raw HTML text of the response body, or ``None`` on failure.
    content_type:
        Value of the ``Content-Type`` response header.
    error:
        Error message string when the fetch failed, otherwise ``None``.
    """

    __slots__ = ("url", "status_code", "html", "content_type", "error")

    def __init__(
        self,
        url: str,
        status_code: int = 0,
        html: Optional[str] = None,
        content_type: str = "",
        error: Optional[str] = None,
    ) -> None:
        self.url = url
        self.status_code = status_code
        self.html = html
        self.content_type = content_type
        self.error = error

    @property
    def ok(self) -> bool:
        """True when the fetch succeeded and HTML was retrieved."""
        return self.html is not None and self.error is None

    def __repr__(self) -> str:
        return (
            f"FetchResult(url={self.url!r}, status_code={self.status_code}, "
            f"ok={self.ok})"
        )


class PageFetcher:
    """
    Fetches web pages with automatic retry and exponential back-off.

    Parameters
    ----------
    user_agent:
        User-Agent header value.
    timeout:
        Per-request timeout in seconds.
    retries:
        Number of retry attempts after a failed request.
    backoff:
        Back-off multiplier between retries (seconds × attempt number).
    extra_headers:
        Additional HTTP headers merged into every request.
    logger:
        Logger instance; defaults to the module logger.
    """

    def __init__(
        self,
        user_agent: str = "PythonScraper/1.0",
        timeout: int = 15,
        retries: int = 3,
        backoff: float = 2.0,
        extra_headers: Optional[dict] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.logger = logger or logging.getLogger(__name__)

        self._session = requests.Session()

        # Configure urllib3-level retries for transient connection errors
        retry_strategy = Retry(
            total=0,  # We handle retries ourselves for finer control
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self._session.mount("http://", adapter)
        self._session.mount("https://", adapter)

        # Build default headers
        self._session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
                ),
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
            }
        )
        if extra_headers:
            self._session.headers.update(extra_headers)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def fetch(self, url: str) -> FetchResult:
        """
        Download *url* and return a :class:`FetchResult`.

        Retries up to ``self.retries`` times with exponential back-off.
        Non-HTML content types (images, PDFs, etc.) are skipped gracefully.
        """
        last_error: Optional[str] = None

        for attempt in range(1, self.retries + 2):  # +2 so attempt 1 is the first try
            try:
                self.logger.debug("Fetching %s (attempt %d)", url, attempt)
                response = self._session.get(url, timeout=self.timeout, allow_redirects=True)

                content_type = response.headers.get("Content-Type", "")

                # Skip non-HTML responses (binary assets, etc.)
                if response.status_code == 200 and not self._is_html(content_type):
                    return FetchResult(
                        url=response.url,
                        status_code=response.status_code,
                        content_type=content_type,
                        error=f"Skipped non-HTML content type: {content_type}",
                    )

                if response.status_code == 200:
                    # response.text uses requests' guessed encoding, which
                    # defaults to ISO-8859-1 when the server omits a charset.
                    # That corrupts UTF-8 characters (₹, Hindi, em-dashes …).
                    # We override with the charset from the Content-Type header
                    # if present, otherwise fall back to apparent_encoding
                    # (chardet/charset-normalizer detection), then utf-8.
                    declared = response.encoding or ""
                    # requests sets encoding to ISO-8859-1 when none is declared
                    # for text/html — don't trust that; use detection instead.
                    if declared.lower() in ("", "iso-8859-1", "latin-1"):
                        detected = response.apparent_encoding or "utf-8"
                        response.encoding = detected
                    html_text = response.text
                    return FetchResult(
                        url=response.url,
                        status_code=response.status_code,
                        html=html_text,
                        content_type=content_type,
                    )

                # 4xx errors are not worth retrying
                if 400 <= response.status_code < 500:
                    return FetchResult(
                        url=url,
                        status_code=response.status_code,
                        error=f"HTTP {response.status_code} — client error",
                    )

                last_error = f"HTTP {response.status_code}"
                self.logger.warning(
                    "Attempt %d/%d failed for %s: %s",
                    attempt,
                    self.retries + 1,
                    url,
                    last_error,
                )

            except requests.exceptions.Timeout:
                last_error = "Request timed out"
                self.logger.warning("Attempt %d/%d timed out for %s", attempt, self.retries + 1, url)

            except requests.exceptions.ConnectionError as exc:
                last_error = f"Connection error: {exc}"
                self.logger.warning(
                    "Attempt %d/%d connection error for %s: %s", attempt, self.retries + 1, url, exc
                )

            except requests.exceptions.RequestException as exc:
                last_error = str(exc)
                self.logger.warning(
                    "Attempt %d/%d request error for %s: %s", attempt, self.retries + 1, url, exc
                )

            # Back-off before next retry (don't sleep after the last attempt)
            if attempt <= self.retries:
                sleep_time = self.backoff * attempt
                self.logger.debug("Backing off %.1fs before retry", sleep_time)
                time.sleep(sleep_time)

        return FetchResult(url=url, error=last_error or "Unknown error after retries")

    def close(self) -> None:
        """Release the underlying requests session."""
        self._session.close()

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _is_html(content_type: str) -> bool:
        """Return True if the Content-Type suggests an HTML document."""
        ct = content_type.lower()
        return "text/html" in ct or "application/xhtml" in ct

    def __enter__(self) -> "PageFetcher":
        return self

    def __exit__(self, *args) -> None:
        self.close()
