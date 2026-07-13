"""
scraper/utils.py
----------------
Shared utility functions used across the scraper package.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse


def sanitise_domain(domain: str) -> str:
    """
    Return a filesystem-safe version of *domain*.

    Strips the leading ``www.`` prefix and replaces characters that are
    problematic on common operating systems (Windows, macOS, Linux).

    Examples
    --------
    >>> sanitise_domain("www.example.com")
    'example.com'
    >>> sanitise_domain("my-site.org:8080")
    'my-site.org_8080'
    """
    # Strip leading www.
    if domain.lower().startswith("www."):
        domain = domain[4:]

    # Replace unsafe filesystem characters
    domain = re.sub(r"[<>:\"/\\|?*]", "_", domain)
    return domain


def url_to_filename(url: str, base_url: str) -> str:
    """
    Convert a URL into a filesystem-safe filename stem (no extension).

    The homepage maps to ``index``; other paths use the URL path with
    slashes replaced by underscores.

    Parameters
    ----------
    url:
        The full URL of the page.
    base_url:
        Scheme + netloc of the site (used to strip the common prefix).

    Examples
    --------
    >>> url_to_filename("https://example.com/", "https://example.com")
    'index'
    >>> url_to_filename("https://example.com/about/team", "https://example.com")
    'about_team'
    >>> url_to_filename("https://example.com/products?id=42", "https://example.com")
    'products_id_42'
    """
    parsed = urlparse(url)
    path = parsed.path.strip("/")
    query = parsed.query

    # Homepage
    if not path and not query:
        return "index"

    # Build a name from path + query
    parts = []
    if path:
        # Replace slashes and dots with underscores
        path_part = re.sub(r"[/.]", "_", path)
        path_part = re.sub(r"[^a-zA-Z0-9_\-]", "_", path_part)
        parts.append(path_part)

    if query:
        query_part = re.sub(r"[^a-zA-Z0-9_\-]", "_", query)
        parts.append(query_part)

    name = "_".join(filter(None, parts))

    # Truncate to avoid OS filename length limits (255 bytes on most systems)
    if len(name) > 200:
        name = name[:200]

    return name or "index"


def normalise_url(url: str) -> str:
    """
    Return a normalised form of *url* suitable for deduplication.

    - Lowercases the scheme and host.
    - Strips trailing slashes from the path.
    - Removes URL fragments.
    """
    parsed = urlparse(url)
    normalised = parsed._replace(
        scheme=parsed.scheme.lower(),
        netloc=parsed.netloc.lower(),
        path=parsed.path.rstrip("/") or "/",
        fragment="",
    )
    return normalised.geturl()
