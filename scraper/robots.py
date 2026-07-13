"""
scraper/robots.py
-----------------
Fetches and parses a site's robots.txt so the crawler can respect crawl
delays and blocked paths.  Results are cached per domain so the file is
only downloaded once per run.
"""

import time
import threading
from functools import lru_cache
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
from typing import Optional

import requests


# Module-level lock ensures the cache is thread-safe
_lock = threading.Lock()


class RobotsHandler:
    """
    Thin wrapper around :class:`urllib.robotparser.RobotFileParser` with
    per-domain caching and a configurable user-agent.

    Parameters
    ----------
    user_agent:
        The User-Agent string to match against robots.txt rules.
    timeout:
        Seconds to wait when fetching robots.txt.
    """

    def __init__(self, user_agent: str = "*", timeout: int = 10) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self._cache: dict[str, RobotFileParser] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _get_parser(self, base_url: str) -> Optional[RobotFileParser]:
        """
        Return the cached (or freshly fetched) RobotFileParser for *base_url*.
        Returns None if robots.txt could not be retrieved.
        """
        with self._lock:
            if base_url in self._cache:
                return self._cache[base_url]

        robots_url = f"{base_url.rstrip('/')}/robots.txt"
        parser = RobotFileParser(robots_url)

        try:
            # RobotFileParser.read() uses urllib internally; swap it out so we
            # can apply our own timeout via requests.
            response = requests.get(
                robots_url,
                timeout=self.timeout,
                headers={"User-Agent": self.user_agent},
            )
            if response.status_code == 200:
                parser.parse(response.text.splitlines())
            else:
                # No robots.txt or inaccessible — allow everything
                parser.parse([])
        except Exception:
            parser.parse([])

        with self._lock:
            self._cache[base_url] = parser

        return parser

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def is_allowed(self, url: str) -> bool:
        """
        Return True if *url* is allowed to be fetched according to robots.txt.

        Parameters
        ----------
        url:
            The full URL being checked.
        """
        parsed = urlparse(url)
        base_url = f"{parsed.scheme}://{parsed.netloc}"
        parser = self._get_parser(base_url)
        if parser is None:
            return True  # Allow when we can't determine rules
        return parser.can_fetch(self.user_agent, url)

    def get_crawl_delay(self, base_url: str, default: float = 1.0) -> float:
        """
        Return the crawl delay (seconds) advertised in robots.txt, falling back
        to *default* if none is specified.

        Parameters
        ----------
        base_url:
            Scheme + netloc, e.g. ``"https://example.com"``.
        default:
            Fallback delay in seconds.
        """
        parser = self._get_parser(base_url)
        if parser is None:
            return default

        delay = parser.crawl_delay(self.user_agent)
        if delay is None:
            # Some sites advertise a request rate instead of a delay
            rate = parser.request_rate(self.user_agent)
            if rate is not None:
                delay = rate.seconds / rate.requests
        return float(delay) if delay is not None else default
