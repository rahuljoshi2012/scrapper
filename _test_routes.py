"""Route smoke tests using Flask test client."""
import json
from app import app

client = app.test_client()

# Root
r = client.get('/')
assert r.status_code == 200, f'/ returned {r.status_code}'
assert b'Web Scraper' in r.data
print('GET /                          OK')

# /api/output
r = client.get('/api/output')
assert r.status_code == 200
data = json.loads(r.data)
print(f'GET /api/output                OK  ({len(data)} existing domain(s))')

# /api/jobs (empty)
r = client.get('/api/jobs')
assert r.status_code == 200
print('GET /api/jobs                  OK')

# POST /api/scrape — empty body → 400
r = client.post('/api/scrape', json={'urls': []})
assert r.status_code == 400
print('POST /api/scrape (empty)       400 OK')

# POST /api/scrape — valid → 202
r = client.post('/api/scrape', json={
    'urls': ['https://example.com'],
    'options': {'max_pages': 1}
})
assert r.status_code == 202
job_id = json.loads(r.data)['job_id']
print(f'POST /api/scrape               202 OK  job_id={job_id[:8]}…')

# Download missing domain → 404
r = client.get('/api/download/notreal.xyz')
assert r.status_code == 404
print('GET /api/download/notreal.xyz  404 OK')

# Download existing domain → ZIP
r = client.get('/api/download/quotes.toscrape.com?type=json')
assert r.status_code == 200
assert 'zip' in r.content_type
print('GET /api/download (json)       ZIP OK')

# Download all → ZIP
r = client.get('/api/download-all')
assert r.status_code == 200
assert 'zip' in r.content_type
print('GET /api/download-all          ZIP OK')

print('\n=== ALL ROUTE CHECKS PASSED ===')
