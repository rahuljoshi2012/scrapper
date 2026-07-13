"""Fetch quotes.toscrape.com and print the actual DOM structure we should be capturing."""
import requests
from bs4 import BeautifulSoup

r = requests.get("https://quotes.toscrape.com", timeout=10)
soup = BeautifulSoup(r.text, "lxml")

# Show what is visually on the page
print("=== ACTUAL PAGE STRUCTURE ===\n")

# Quote blocks
print("--- QUOTES ---")
for q in soup.select(".quote"):
    text   = q.select_one(".text")
    author = q.select_one(".author")
    tags   = [t.get_text() for t in q.select(".tag")]
    print(f"  QUOTE:  {text.get_text(strip=True)[:80] if text else None}")
    print(f"  AUTHOR: {author.get_text(strip=True) if author else None}")
    print(f"  TAGS:   {tags}")
    print()

# Top tags sidebar
print("--- TOP TAGS ---")
for t in soup.select(".tag-item a"):
    print(f"  {t.get_text(strip=True)}")
