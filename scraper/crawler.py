"""
scraper/crawler.py
------------------
Orchestrates crawling a single website:

1. Starts from the seed URL.
2. Discovers internal links via BFS.
3. Downloads each page's HTML (concurrently, with crawl-delay).
4. Extracts structured data with PageExtractor.
5. Saves HTML + JSON via JsonHandler.
6. Writes a combined website_data.json when finished.
"""

from __future__ import annotations

import re
import time
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from tqdm import tqdm

from config import ScraperConfig
from scraper.fetcher import PageFetcher, FetchResult
from scraper.extractor import PageExtractor
from scraper.json_handler import JsonHandler
from scraper.robots import RobotsHandler
from scraper.logger import get_logger
from scraper.utils import url_to_filename, sanitise_domain


class SiteCrawler:
    """
    Crawls one website end-to-end.

    Parameters
    ----------
    seed_url:
        The starting URL (homepage or any entry point).
    config:
        Shared :class:`~config.ScraperConfig` instance.
    output_root:
        Root output directory; a subdirectory named after the domain is
        created inside it automatically.
    """

    def __init__(
        self,
        seed_url: str,
        config: ScraperConfig,
        output_root: Path,
    ) -> None:
        self.seed_url = seed_url.rstrip("/")
        self.config = config

        parsed = urlparse(seed_url)
        self.domain = sanitise_domain(parsed.netloc)
        self.base_url = f"{parsed.scheme}://{parsed.netloc}"

        # Directory layout — html/ only created when save_html is enabled
        self.site_dir = output_root / self.domain
        self.json_dir = self.site_dir / "json"
        self.html_dir = self.site_dir / "html"

        self.site_dir.mkdir(parents=True, exist_ok=True)
        self.json_dir.mkdir(parents=True, exist_ok=True)
        if config.save_html:
            self.html_dir.mkdir(parents=True, exist_ok=True)

        # Logger writes to console + domain-specific logs.txt
        self.logger = get_logger(
            name=self.domain,
            log_file=self.site_dir / "logs.txt",
            level=config.log_level,
        )

        self.fetcher = PageFetcher(
            user_agent=config.user_agent,
            timeout=config.timeout,
            retries=config.retries,
            backoff=config.retry_backoff,
            extra_headers=config.headers,
            logger=self.logger,
        )

        self.robots = RobotsHandler(
            user_agent=config.user_agent,
            timeout=config.timeout,
        )

        self.json_handler = JsonHandler(json_dir=self.json_dir, logger=self.logger)

        # Crawl state
        self._visited: set[str] = set()
        self._queue: deque[str] = deque()
        self._lock = threading.Lock()
        self._page_data: list[dict] = []  # Accumulated for combined JSON

    # ------------------------------------------------------------------ #
    # Public entry point
    # ------------------------------------------------------------------ #

    def crawl(self) -> dict:
        """
        Run the full crawl and return a summary dict suitable for
        inclusion in ``summary.json``.
        """
        self.logger.info("=== Starting crawl: %s ===", self.seed_url)
        self._queue.append(self.seed_url)

        pages_scraped = 0
        pages_failed = 0

        # Determine effective crawl delay
        crawl_delay = self.config.crawl_delay
        if self.config.respect_robots_txt:
            crawl_delay = max(
                crawl_delay,
                self.robots.get_crawl_delay(self.base_url, default=self.config.crawl_delay),
            )
        self.logger.info("Crawl delay: %.1f s", crawl_delay)

        with tqdm(desc=f"  {self.domain}", unit="page", leave=False) as progress:
            with ThreadPoolExecutor(max_workers=self.config.max_workers) as pool:
                futures = {}

                while self._queue or futures:
                    # Drain the queue and submit new work
                    while self._queue:
                        if len(self._visited) >= self.config.max_pages_per_site:
                            self._queue.clear()
                            break

                        url = self._queue.popleft()

                        with self._lock:
                            if url in self._visited:
                                continue
                            self._visited.add(url)

                        # robots.txt check
                        if self.config.respect_robots_txt and not self.robots.is_allowed(url):
                            self.logger.info("robots.txt disallows %s — skipping", url)
                            continue

                        future = pool.submit(self._process_page, url, crawl_delay)
                        futures[future] = url

                    # Collect completed futures
                    done = [f for f in futures if f.done()]
                    for future in done:
                        url = futures.pop(future)
                        try:
                            result = future.result()
                            if result["success"]:
                                pages_scraped += 1
                                self._page_data.append(result["data"])

                                # Enqueue discovered links
                                for link in result.get("links", []):
                                    with self._lock:
                                        if (
                                            link not in self._visited
                                            and len(self._visited) < self.config.max_pages_per_site
                                        ):
                                            self._queue.append(link)
                            else:
                                pages_failed += 1
                        except Exception as exc:
                            self.logger.error("Unhandled error processing %s: %s", url, exc)
                            pages_failed += 1

                        progress.update(1)

                    if not done:
                        time.sleep(0.05)  # Brief yield to avoid busy-wait

        # Write combined website JSON
        combined_path = self.site_dir / "website_data.json"
        self.json_handler.save_combined(combined_path, self._page_data)

        self.logger.info(
            "=== Crawl complete: %s | scraped=%d, failed=%d ===",
            self.domain,
            pages_scraped,
            pages_failed,
        )

        return {
            "domain": self.domain,
            "seed_url": self.seed_url,
            "pages_scraped": pages_scraped,
            "pages_failed": pages_failed,
            "output_dir": str(self.site_dir),
        }

    # ------------------------------------------------------------------ #
    # Per-page processing (runs in thread pool)
    # ------------------------------------------------------------------ #

    def _process_page(self, url: str, crawl_delay: float) -> dict:
        """
        Fetch, save HTML, extract data, save JSON for one page.

        Returns a result dict with keys: ``success``, ``data``, ``links``.
        """
        self.logger.info("Scraping: %s", url)

        # Respect crawl delay (per-domain, across all threads)
        time.sleep(crawl_delay)

        result = self.fetcher.fetch(url)

        if not result.ok:
            self.logger.warning("Failed to fetch %s: %s", url, result.error)
            return {"success": False, "url": url, "error": result.error}

        filename = url_to_filename(url, self.base_url)

        # Save raw HTML
        if self.config.save_html:
            html_path = self.html_dir / f"{filename}.html"
            try:
                html_path.write_text(result.html, encoding="utf-8")
                self.logger.debug("Saved HTML → %s", html_path)
            except OSError as exc:
                self.logger.error("Could not save HTML for %s: %s", url, exc)

        # Extract structured data
        extractor = PageExtractor(base_url=result.url)
        page_data = extractor.extract(result.html)
        internal_links = extractor.extract_internal_links(result.html)

        # Save per-page JSON
        self.json_handler.save_page(filename, page_data)

        return {
            "success": True,
            "data": page_data,
            "links": internal_links,
        }
