"""
scraper/extractor.py
--------------------
Extracts structured data from raw HTML using BeautifulSoup4 + lxml.

Design principle
----------------
The JSON output mirrors what a human *sees* on the page — same headings,
same groupings, same section names.  We do NOT flatten everything into
generic "paragraphs" and "links" buckets.

Strategy
--------
1.  Strip all noise tags (script, style, nav, footer, ads) from the DOM.
2.  Walk the cleaned body, grouping content under the nearest heading that
    precedes it — exactly like a reader would.
3.  Within each section, detect the repeated-block pattern (cards, quotes,
    products, articles, etc.) and return them as a list of dicts with the
    same field names used on the page (derived from class names / labels).
4.  Preserve generic fallback fields (title, meta, images, tables) for
    pages that don't have obvious sections.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag


# ── Tags we always strip before any processing ────────────────────────────
_STRIP_TAGS = {
    "script", "style", "noscript", "iframe", "svg", "canvas",
    "header", "footer", "nav", "aside",
    "form", "button", "input", "select", "textarea",
    "meta", "link", "head",
}

# ── Tags that carry no useful text on their own ───────────────────────────
_INLINE_TAGS = {"a", "span", "em", "strong", "b", "i", "u", "small",
                "abbr", "cite", "code", "mark", "s", "sub", "sup", "time"}

# ── Heading tags ──────────────────────────────────────────────────────────
_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}


class PageExtractor:
    """
    Extracts structured data from an HTML page.

    The output JSON reflects the visual hierarchy of the page:
    sections are named after the heading that introduces them, and
    repeated content blocks (cards, quotes, products …) are returned
    as typed lists rather than undifferentiated strings.

    Parameters
    ----------
    base_url:
        Canonical URL of the page being parsed.
    """

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        parsed = urlparse(base_url)
        self.base_domain = parsed.netloc

    # ── Public API ─────────────────────────────────────────────────────

    def extract(self, html: str) -> dict[str, Any]:
        """
        Parse *html* and return a structured dict that mirrors the page layout.

        Top-level keys
        --------------
        url             canonical URL
        title           <title> text
        meta            description, keywords, author, og/twitter cards
        sections        list of {heading, content} objects — one per visual section
        images          all images with alt + src
        tables          all data tables
        structured_data parsed JSON-LD dicts (never raw script text)
        canonical_url   <link rel=canonical> href
        """
        soup = BeautifulSoup(html, "lxml")
        self._strip_noise(soup)

        return {
            "url":             self.base_url,
            "title":           self._extract_title(soup),
            "meta":            self._extract_meta(soup),
            "sections":        self._extract_sections(soup),
            "images":          self._extract_images(soup),
            "tables":          self._extract_tables(soup),
            "structured_data": self._extract_structured_data(soup),
            "canonical_url":   self._extract_canonical(soup),
        }

    def extract_internal_links(self, html: str) -> list[str]:
        """Return deduplicated absolute internal URLs."""
        soup = BeautifulSoup(html, "lxml")
        urls: list[str] = []
        seen: set[str] = set()

        for tag in soup.find_all("a", href=True):
            href = tag["href"].strip()
            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue
            absolute = urljoin(self.base_url, href)
            parsed = urlparse(absolute)
            clean = parsed._replace(fragment="").geturl()
            if parsed.netloc == self.base_domain and clean not in seen:
                seen.add(clean)
                urls.append(clean)

        return urls

    # ── Noise removal ──────────────────────────────────────────────────

    @staticmethod
    def _strip_noise(soup: BeautifulSoup) -> None:
        """Remove tags that never contain useful content."""
        for tag in soup.find_all(_STRIP_TAGS):
            tag.decompose()
        # Also strip hidden elements
        for tag in soup.find_all(style=re.compile(r"display\s*:\s*none", re.I)):
            tag.decompose()
        for tag in soup.find_all(attrs={"aria-hidden": "true"}):
            tag.decompose()

    # ── Section extraction ─────────────────────────────────────────────

    def _extract_sections(self, soup: BeautifulSoup) -> list[dict[str, Any]]:
        """
        Walk the body and group content under the nearest preceding heading.

        Each section gets:
          heading   — text of the heading (or "Main" for pre-heading content)
          level     — "h1" … "h6"
          content   — list of content items (text blocks, card lists, links …)
        """
        body = soup.find("body") or soup
        sections: list[dict[str, Any]] = []
        current_heading = "Main"
        current_level = "h1"
        current_items: list[Any] = []

        def flush():
            nonlocal current_items
            if current_items:
                sections.append({
                    "heading": current_heading,
                    "level":   current_level,
                    "content": current_items,
                })
            current_items = []

        for element in body.descendants:
            if not isinstance(element, Tag):
                continue
            # Only process direct-ish block elements, not nested ones
            if element.parent and element.parent.name in _INLINE_TAGS:
                continue

            name = element.name

            # New heading → start a new section
            if name in _HEADING_TAGS:
                text = element.get_text(" ", strip=True)
                if text:
                    flush()
                    current_heading = text
                    current_level = name
                continue

            # Article / section containers → try to detect repeated blocks
            if name in ("div", "article", "section", "main", "ul", "ol"):
                blocks = self._try_extract_blocks(element)
                if blocks:
                    current_items.extend(blocks)
                    # Skip descendants — we handled them
                    continue

            # Paragraph / standalone text
            if name == "p":
                text = element.get_text(" ", strip=True)
                if text:
                    current_items.append({"type": "text", "value": text})
                continue

            # Definition lists — key:value pairs as they appear on the page
            if name == "dl":
                pairs = self._extract_dl(element)
                if pairs:
                    current_items.append({"type": "definition_list", "items": pairs})
                continue

            # Blockquote
            if name == "blockquote":
                text = element.get_text(" ", strip=True)
                if text:
                    current_items.append({"type": "blockquote", "value": text})
                continue

        flush()

        # Filter out empty sections
        return [s for s in sections if s["content"]]

    def _try_extract_blocks(self, container: Tag) -> list[dict[str, Any]]:
        """
        If *container* holds ≥2 sibling elements that share the same
        structure (same tag + same class set), treat them as a list of
        repeating content blocks — e.g. quote cards, product tiles,
        article previews.

        Returns a list of block dicts, or [] if no repeating pattern found.
        """
        # Candidate children: direct child tags that aren't purely structural
        children = [c for c in container.children
                    if isinstance(c, Tag) and c.name not in ("br", "hr")]

        if len(children) < 2:
            return []

        # Group by (tag_name, frozenset_of_classes)
        def sig(tag: Tag) -> tuple:
            return (tag.name, frozenset(tag.get("class") or []))

        from collections import Counter
        counts = Counter(sig(c) for c in children)
        dominant_sig, dominant_count = counts.most_common(1)[0]

        # Need at least 2 repeating elements to call it a block list
        if dominant_count < 2:
            return []

        # Extract each matching child as a structured dict
        blocks = []
        block_type = self._infer_block_type(dominant_sig[1])

        for child in children:
            if sig(child) != dominant_sig:
                continue
            block = self._extract_block_fields(child)
            if block:
                block["_type"] = block_type
                blocks.append(block)

        if not blocks:
            return []

        return [{"type": "block_list", "block_type": block_type, "items": blocks}]

    def _infer_block_type(self, classes: frozenset) -> str:
        """
        Guess a human-readable block type from the CSS class names.
        Falls back to "item" if nothing useful is found.
        """
        priority = [
            "quote", "product", "article", "post", "card", "item",
            "result", "listing", "entry", "review", "comment", "news",
            "job", "event", "place", "recipe", "movie", "book",
        ]
        class_str = " ".join(sorted(classes)).lower()
        for keyword in priority:
            if keyword in class_str:
                return keyword
        # Use first non-generic class name
        for cls in sorted(classes):
            if cls not in ("active", "selected", "first", "last", "odd", "even",
                           "row", "col", "container", "wrapper", "inner", "outer"):
                return cls.replace("-", "_").replace(" ", "_") or "item"
        return "item"

    def _extract_block_fields(self, tag: Tag) -> dict[str, Any]:
        """
        Extract all meaningful text fields from a single content block.
        Field names are derived from the element's class name so they match
        what the page calls them (e.g. class="author" → "author": "...").
        """
        fields: dict[str, Any] = {}

        for child in tag.find_all(True):
            classes = child.get("class") or []
            text = child.get_text(" ", strip=True)
            if not text:
                continue

            # Use the most specific class name as the field name
            field_name = None
            for cls in classes:
                clean = cls.lower().replace("-", "_")
                # Skip layout/utility classes
                if clean not in ("active", "row", "col", "container",
                                 "wrapper", "inner", "outer", "clearfix"):
                    field_name = clean
                    break

            if not field_name:
                # Fall back to tag name
                field_name = child.name

            # Don't overwrite a rich field with a shorter nested version
            if field_name in fields:
                if len(text) > len(str(fields[field_name])):
                    fields[field_name] = text
            else:
                fields[field_name] = text

            # Capture href for anchor tags
            if child.name == "a" and child.get("href"):
                href = urljoin(self.base_url, child["href"].strip())
                fields[field_name + "_url"] = href

        return fields

    # ── Other extractors ───────────────────────────────────────────────

    @staticmethod
    def _extract_title(soup: BeautifulSoup) -> Optional[str]:
        tag = soup.find("title")
        return tag.get_text(strip=True) or None if tag else None

    @staticmethod
    def _extract_meta(soup: BeautifulSoup) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "description": None, "keywords": None, "author": None,
            "robots": None, "og": {}, "twitter": {},
        }
        for tag in soup.find_all("meta"):
            name = (tag.get("name") or tag.get("property") or "").lower().strip()
            content = (tag.get("content") or "").strip() or None
            if   name == "description":      meta["description"] = content
            elif name == "keywords":         meta["keywords"]    = content
            elif name == "author":           meta["author"]      = content
            elif name == "robots":           meta["robots"]      = content
            elif name.startswith("og:"):     meta["og"][name[3:]]     = content
            elif name.startswith("twitter:"): meta["twitter"][name[8:]] = content
        return meta

    def _extract_images(self, soup: BeautifulSoup) -> list[dict[str, Optional[str]]]:
        images = []
        for tag in soup.find_all("img"):
            src = (tag.get("src") or tag.get("data-src") or
                   tag.get("data-lazy-src") or "").strip()
            if not src:
                continue
            images.append({
                "alt": tag.get("alt", "").strip() or None,
                "src": urljoin(self.base_url, src),
            })
        return images

    @staticmethod
    def _extract_tables(soup: BeautifulSoup) -> list[dict[str, Any]]:
        tables = []
        for tbl in soup.find_all("table"):
            caption_tag = tbl.find("caption")
            caption = caption_tag.get_text(strip=True) if caption_tag else None

            headers: list[Optional[str]] = []
            thead = tbl.find("thead")
            if thead:
                headers = [th.get_text(strip=True) or None
                           for th in thead.find_all("th")]

            tbody = tbl.find("tbody") or tbl
            rows = []
            for tr in tbody.find_all("tr"):
                cells = [td.get_text(strip=True) or None
                         for td in tr.find_all(["td", "th"])]
                if cells:
                    rows.append(cells)

            # If we have headers, represent each row as a dict
            if headers and rows:
                dicts = []
                for row in rows:
                    dicts.append({
                        (headers[i] or f"col_{i}"): row[i]
                        for i in range(min(len(headers), len(row)))
                    })
                tables.append({"caption": caption, "headers": headers, "rows": dicts})
            else:
                tables.append({"caption": caption, "headers": headers or None, "rows": rows})

        return tables

    @staticmethod
    def _extract_dl(dl_tag: Tag) -> list[dict[str, str]]:
        """Extract <dl> as [{term: ..., definition: ...}]."""
        pairs = []
        current_term = None
        for child in dl_tag.children:
            if not isinstance(child, Tag):
                continue
            if child.name == "dt":
                current_term = child.get_text(" ", strip=True)
            elif child.name == "dd" and current_term:
                pairs.append({
                    "term":       current_term,
                    "definition": child.get_text(" ", strip=True),
                })
        return pairs

    @staticmethod
    def _extract_structured_data(soup: BeautifulSoup) -> list[Any]:
        """Parse JSON-LD blocks into dicts. Never stores raw script text."""
        data = []
        for script in soup.find_all("script", type="application/ld+json"):
            raw = script.string
            if not raw or not raw.strip():
                continue
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, (dict, list)):
                    data.append(parsed)
            except (ValueError, TypeError):
                pass
        return data

    @staticmethod
    def _extract_canonical(soup: BeautifulSoup) -> Optional[str]:
        tag = soup.find("link", rel=lambda r: r and "canonical" in r)
        return (tag.get("href") or None) if tag else None
