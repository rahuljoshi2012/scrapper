#!/usr/bin/env python3
"""
main.py
-------
Entry point for the Python Website Scraper.

Usage examples
--------------
# Scrape one site with default settings
python main.py https://example.com

# Scrape multiple sites
python main.py https://example.com https://quotes.toscrape.com

# Override common options
python main.py https://example.com \\
    --output-dir my_output \\
    --max-pages 20 \\
    --workers 3 \\
    --delay 2.0 \\
    --timeout 20 \\
    --retries 5 \\
    --no-robots \\
    --log-level DEBUG
"""

import argparse
import sys

from config import ScraperConfig
from scraper.orchestrator import ScraperOrchestrator


def parse_args(argv: "list[str] | None" = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scraper",
        description="Scrape websites and export structured JSON data.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    # Positional: one or more seed URLs
    parser.add_argument(
        "urls",
        nargs="+",
        metavar="URL",
        help="Seed URL(s) to scrape (e.g. https://example.com).",
    )

    # Output
    parser.add_argument(
        "--output-dir",
        default="output",
        metavar="DIR",
        help="Root directory for all scraped output.",
    )

    # Crawl limits
    parser.add_argument(
        "--max-pages",
        type=int,
        default=50,
        metavar="N",
        help="Maximum pages to scrape per website.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=5,
        metavar="N",
        help="Concurrent worker threads per site.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        metavar="SECS",
        help="Minimum crawl delay between requests (seconds).",
    )

    # Network
    parser.add_argument(
        "--timeout",
        type=int,
        default=15,
        metavar="SECS",
        help="HTTP request timeout in seconds.",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        metavar="N",
        help="Number of retry attempts for failed requests.",
    )
    parser.add_argument(
        "--user-agent",
        default="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        metavar="UA",
        help="HTTP User-Agent string.",
    )

    # Behaviour flags
    parser.add_argument(
        "--no-robots",
        action="store_true",
        help="Ignore robots.txt restrictions (use responsibly).",
    )
    parser.add_argument(
        "--follow-external",
        action="store_true",
        help="Follow links that point to other domains.",
    )
    parser.add_argument(
        "--no-html",
        action="store_true",
        help="Skip saving raw HTML files (only save JSON).",
    )

    # Logging
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity.",
    )

    return parser.parse_args(argv)


def build_config(args: argparse.Namespace) -> ScraperConfig:
    """Translate parsed CLI arguments into a ScraperConfig."""
    return ScraperConfig(
        output_dir=args.output_dir,
        max_pages_per_site=args.max_pages,
        max_workers=args.workers,
        crawl_delay=args.delay,
        timeout=args.timeout,
        retries=args.retries,
        user_agent=args.user_agent,
        respect_robots_txt=not args.no_robots,
        follow_external_links=args.follow_external,
        save_html=not args.no_html,
        log_level=args.log_level,
    )


def main(argv: "list[str] | None" = None) -> int:
    args = parse_args(argv)
    config = build_config(args)
    orchestrator = ScraperOrchestrator(config=config)
    orchestrator.run(args.urls)
    return 0


if __name__ == "__main__":
    sys.exit(main())
