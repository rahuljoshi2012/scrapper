"""
config.py
---------
Central configuration for the web scraper. All tunable parameters live here
so you can adjust behaviour without touching scraper logic.
"""

from dataclasses import dataclass, field
from typing import List


@dataclass
class ScraperConfig:
    # ------------------------------------------------------------------ #
    # Network
    # ------------------------------------------------------------------ #
    timeout: int = 15
    """Request timeout in seconds."""

    retries: int = 3
    """Number of times to retry a failed request before giving up."""

    retry_backoff: float = 2.0
    """Exponential backoff multiplier between retries (seconds)."""

    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    )
    """HTTP User-Agent header sent with every request."""

    headers: dict = field(default_factory=lambda: {})
    """Extra HTTP headers merged into every request."""

    # ------------------------------------------------------------------ #
    # Crawling
    # ------------------------------------------------------------------ #
    crawl_delay: float = 1.0
    """Minimum pause (seconds) between requests to the same domain."""

    max_workers: int = 5
    """Maximum number of concurrent worker threads per domain."""

    max_pages_per_site: int = 50
    """Hard cap on how many pages are scraped per website."""

    respect_robots_txt: bool = True
    """When True, skip URLs disallowed by the site's robots.txt."""

    follow_external_links: bool = False
    """When True, follow links that point to other domains."""

    allowed_schemes: List[str] = field(default_factory=lambda: ["http", "https"])
    """URL schemes considered valid for crawling."""

    # ------------------------------------------------------------------ #
    # Output
    # ------------------------------------------------------------------ #
    output_dir: str = "output"
    """Root directory where all scraped data is stored."""

    save_html: bool = False
    """Persist the raw HTML of every scraped page. Off by default — raw HTML
    contains website scripts that trigger antivirus false-positives."""

    # ------------------------------------------------------------------ #
    # Logging
    # ------------------------------------------------------------------ #
    log_level: str = "INFO"
    """Python logging level: DEBUG | INFO | WARNING | ERROR."""


# Default config instance — import this throughout the project
DEFAULT_CONFIG = ScraperConfig()
