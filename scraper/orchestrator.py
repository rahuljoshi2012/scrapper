"""
scraper/orchestrator.py
-----------------------
Top-level orchestrator: runs SiteCrawler for each supplied URL,
collects per-site summaries, and writes the root ``summary.json``.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List

from tqdm import tqdm

from config import ScraperConfig, DEFAULT_CONFIG
from scraper.crawler import SiteCrawler
from scraper.logger import get_root_logger
from scraper.utils import normalise_url


class ScraperOrchestrator:
    """
    Coordinates scraping of multiple websites.

    Parameters
    ----------
    config:
        Shared configuration applied to every site crawl.
    """

    def __init__(self, config: ScraperConfig = DEFAULT_CONFIG) -> None:
        self.config = config
        self.output_root = Path(config.output_dir)
        self.output_root.mkdir(parents=True, exist_ok=True)
        self.logger = get_root_logger(level=config.log_level)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def run(self, urls: List[str]) -> None:
        """
        Scrape all *urls* and write results to ``config.output_dir``.

        Sites are scraped sequentially to avoid hammering multiple domains
        at once (within each site, pages are fetched concurrently per
        ``config.max_workers``).

        Parameters
        ----------
        urls:
            List of seed URLs, e.g. ``["https://example.com", "https://amazon.in"]``.
        """
        if not urls:
            self.logger.warning("No URLs provided — nothing to scrape.")
            return

        # Deduplicate + normalise
        seen: set[str] = set()
        clean_urls: list[str] = []
        for url in urls:
            norm = normalise_url(url)
            if norm not in seen:
                seen.add(norm)
                clean_urls.append(url)

        self.logger.info("Scraping %d website(s)...", len(clean_urls))
        start_time = time.time()

        summaries: list[dict] = []

        with tqdm(total=len(clean_urls), desc="Websites", unit="site") as outer_bar:
            for url in clean_urls:
                outer_bar.set_postfix_str(url)
                try:
                    crawler = SiteCrawler(
                        seed_url=url,
                        config=self.config,
                        output_root=self.output_root,
                    )
                    summary = crawler.crawl()
                    summaries.append(summary)
                except Exception as exc:
                    self.logger.error("Fatal error crawling %s: %s", url, exc, exc_info=True)
                    summaries.append(
                        {
                            "seed_url": url,
                            "error": str(exc),
                            "pages_scraped": 0,
                            "pages_failed": 0,
                        }
                    )
                finally:
                    outer_bar.update(1)

        elapsed = time.time() - start_time
        self._write_summary(summaries, elapsed)
        self.logger.info("All done in %.1f s.", elapsed)

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    def _write_summary(self, summaries: list[dict], elapsed: float) -> None:
        """Write the top-level ``summary.json`` file."""
        payload = {
            "total_sites": len(summaries),
            "elapsed_seconds": round(elapsed, 2),
            "sites": summaries,
        }
        out_path = self.output_root / "summary.json"
        try:
            out_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self.logger.info("Summary written → %s", out_path)
        except OSError as exc:
            self.logger.error("Could not write summary.json: %s", exc)
