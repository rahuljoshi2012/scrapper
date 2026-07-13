"""Verify: no scripts in output, JSON-LD parsed as dict not string."""
from scraper.extractor import PageExtractor

html = """
<html><head>
  <title>Test</title>
  <script type="application/ld+json">
    {"@type": "WebPage", "name": "Test Page", "url": "https://example.com"}
  </script>
  <script>alert('xss attempt')</script>
  <script src="/evil.js"></script>
</head><body>
  <h1>Hello</h1>
  <p>Some text here.</p>
</body></html>
"""

ext = PageExtractor("https://example.com")
data = ext.extract(html)

# structured_data should be a parsed dict, not a raw string
assert isinstance(data["structured_data"], list)
assert len(data["structured_data"]) == 1
assert isinstance(data["structured_data"][0], dict), "Must be dict, not string"
assert data["structured_data"][0]["name"] == "Test Page"
print("structured_data is clean dict:", data["structured_data"][0])

# No raw script content anywhere in the output
import json
serialised = json.dumps(data)
assert "alert(" not in serialised, "Raw JS found in output!"
assert "evil.js" not in serialised, "Script src found in output!"
print("No raw script content in JSON output — clean!")

print("\nAll checks passed.")
