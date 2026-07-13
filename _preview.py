import json

# --- index.json (homepage) ---
data = json.loads(open("output/quotes.toscrape.com/json/index.json").read())
print("=== index.json ===")
print("URL    :", data["url"])
print("Title  :", data["title"])
print("Desc   :", data["meta"]["description"])
print("H1s    :", [h["text"] for h in data["headings"] if h["level"] == "h1"])
print("Paras  :", data["paragraphs"][:2])
print("Links  :", len(data["links"]), "total — first 3:", [l["href"] for l in data["links"][:3]])
print("Images :", data["images"])
print()

# --- author page ---
author = json.loads(open("output/quotes.toscrape.com/json/author_Albert-Einstein.json").read())
print("=== author_Albert-Einstein.json ===")
print("Title  :", author["title"])
print("H3s    :", [h["text"] for h in author["headings"] if h["level"] == "h3"])
print("First para:", author["paragraphs"][0] if author["paragraphs"] else None)
print()

# --- summary.json ---
summary = json.loads(open("output/summary.json").read())
print("=== summary.json ===")
print(json.dumps(summary, indent=2))
