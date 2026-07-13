import json
data = json.loads(open('output/quotes.toscrape.com/json/index.json').read())
print(json.dumps(data, indent=2))
