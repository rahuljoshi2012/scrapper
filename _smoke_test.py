"""Quick smoke test — imports and unit-level checks."""
from config import ScraperConfig, DEFAULT_CONFIG
from scraper.logger import get_logger, get_root_logger
from scraper.utils import sanitise_domain, url_to_filename, normalise_url
from scraper.robots import RobotsHandler
from scraper.fetcher import PageFetcher, FetchResult
from scraper.extractor import PageExtractor
from scraper.json_handler import JsonHandler
from scraper.crawler import SiteCrawler
from scraper.orchestrator import ScraperOrchestrator
import main

print("All imports OK")

# --- config ---
assert DEFAULT_CONFIG.timeout == 15
assert DEFAULT_CONFIG.retries == 3
print("config OK")

# --- utils ---
assert sanitise_domain("www.example.com") == "example.com"
assert sanitise_domain("amazon.in") == "amazon.in"
assert url_to_filename("https://example.com/", "https://example.com") == "index"
assert url_to_filename("https://example.com/about", "https://example.com") == "about"
assert url_to_filename("https://example.com/a/b/c", "https://example.com") == "a_b_c"
assert url_to_filename("https://example.com/p?id=1", "https://example.com") == "p_id_1"
norm = normalise_url("https://Example.COM/path/")
assert "example.com" in norm
print("utils OK")

# --- extractor ---
html = """
<html>
<head>
  <title>Test Page</title>
  <meta name="description" content="A test page">
  <link rel="canonical" href="https://example.com/test">
</head>
<body>
  <h1>Hello World</h1>
  <h2>Sub heading</h2>
  <p>First paragraph.</p>
  <p>Second paragraph.</p>
  <a href="/about">About</a>
  <a href="https://external.com">External</a>
  <img src="/logo.png" alt="Logo">
  <ul><li>Item 1</li><li>Item 2</li></ul>
  <table>
    <thead><tr><th>Col A</th><th>Col B</th></tr></thead>
    <tbody><tr><td>1</td><td>2</td></tr></tbody>
  </table>
</body>
</html>
"""
extractor = PageExtractor("https://example.com/test")
data = extractor.extract(html)

assert data["title"] == "Test Page"
assert data["meta"]["description"] == "A test page"
assert data["canonical_url"] == "https://example.com/test"
assert data["headings"][0] == {"level": "h1", "text": "Hello World"}
assert data["headings"][1] == {"level": "h2", "text": "Sub heading"}
assert "First paragraph." in data["paragraphs"]
assert any(l["href"].endswith("/about") for l in data["links"])
assert data["images"][0]["alt"] == "Logo"
assert data["lists"][0]["type"] == "ul"
assert data["lists"][0]["items"] == ["Item 1", "Item 2"]
assert data["tables"][0]["headers"] == ["Col A", "Col B"]
# tbody rows only (thead is in headers, not duplicated in rows)
assert data["tables"][0]["rows"][0] == ["1", "2"]

links = extractor.extract_internal_links(html)
assert any("about" in l for l in links), f"Expected internal link, got: {links}"
assert not any("external.com" in l for l in links)
print("extractor OK")

# --- json_handler ---
import tempfile, json
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    jh = JsonHandler(json_dir=Path(tmp))
    path = jh.save_page("test_page", data)
    assert path is not None and path.exists()
    loaded = json.loads(path.read_text())
    assert loaded["title"] == "Test Page"

    # Combined
    combined = Path(tmp) / "website_data.json"
    result = jh.save_combined(combined, [data, data])
    assert result is not None and result.exists()
    payload = json.loads(result.read_text())
    assert payload["total_pages"] == 2
print("json_handler OK")

# --- fetcher (no network — just test object creation) ---
f = PageFetcher()
assert f.timeout == 15
assert f._is_html("text/html; charset=utf-8") is True
assert f._is_html("image/png") is False
f.close()
print("fetcher OK")

# --- CLI help ---
import sys
try:
    main.parse_args(["--help"])
except SystemExit:
    pass
print("CLI OK")

print("\n=== ALL CHECKS PASSED ===")
