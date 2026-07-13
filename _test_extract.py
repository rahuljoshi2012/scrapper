"""Test new extractor against live quotes.toscrape.com"""
import json
import requests
from scraper.extractor import PageExtractor

r = requests.get("https://quotes.toscrape.com", timeout=10)
ext = PageExtractor("https://quotes.toscrape.com")
data = ext.extract(r.text)

print(json.dumps(data, indent=2, ensure_ascii=False))
