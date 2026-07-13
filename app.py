"""
app.py — Flask UI for the Web Scraper.

Routes
------
GET  /                              Serve the UI
POST /api/scrape                    Start a job  { "urls": [...], "options": {...} }
GET  /api/progress/<job_id>         SSE stream of live events
GET  /api/download/<job_id>/<dom>   Download JSON for one domain (plain .json file)
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, render_template, request, send_file, stream_with_context

from config import ScraperConfig
from scraper.crawler import SiteCrawler
from scraper.utils import sanitise_domain, normalise_url

# ── App setup ──────────────────────────────────────────────────────────────
app = Flask(__name__)

# On Render (and most PaaS), the project directory is read-only after deploy.
# Use /tmp which is always writable, or fall back to a local "output" folder
# for local development.
_OUTPUT_ENV = os.environ.get("OUTPUT_DIR")
if _OUTPUT_ENV:
    OUTPUT_ROOT = Path(_OUTPUT_ENV)
elif not os.access(Path("output").parent, os.W_OK):
    OUTPUT_ROOT = Path("/tmp/scraper_output")
else:
    OUTPUT_ROOT = Path("output")

OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)


@app.after_request
def _security_headers(response):
    """Prevent any scraped content from executing in the browser."""
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# ── Job registry ───────────────────────────────────────────────────────────

class JobState:
    """One scrape job covering N URLs."""

    def __init__(self, job_id: str, urls: list[str]) -> None:
        self.job_id = job_id
        self.urls = urls
        self.status = "queued"
        self.created_at = time.time()
        self.finished_at: float | None = None

        # domain-key → site info
        self.sites: dict[str, dict[str, Any]] = {
            _dk(u): {
                "url": u,
                "status": "pending",
                "pages_scraped": 0,
                "pages_failed": 0,
                "error": None,
                "json_path": None,   # filled when site is done
            }
            for u in urls
        }

        self._q: queue.Queue = queue.Queue()
        # Keep a replay log so late-connecting SSE clients don't miss events
        self._log: list[dict] = []
        self._log_lock = threading.Lock()

    def emit(self, event: str, data: dict) -> None:
        item = {"event": event, "data": data}
        with self._log_lock:
            self._log.append(item)
        self._q.put(item)

    def sse_stream(self):
        """
        Yield SSE-formatted strings until the job finishes.

        If the job already finished before this stream was opened (fast scrapes
        complete in <1s, before the browser opens the EventSource connection),
        replay the full event log immediately so the UI gets all events.
        """
        # Snapshot how many events exist right now
        with self._log_lock:
            replayed_count = len(self._log)
            for item in self._log:
                yield f"event: {item['event']}\ndata: {json.dumps(item['data'])}\n\n"
            already_done = self.status == "done"

        # If job finished before we even opened the stream, we're done
        if already_done:
            return

        # Stream live events, skipping any already replayed from the log
        seen = replayed_count
        while True:
            try:
                item = self._q.get(timeout=25)
            except queue.Empty:
                yield ": ping\n\n"
                # Re-check if job finished while we were waiting
                if self.status == "done":
                    # Flush any remaining log entries we haven't sent yet
                    with self._log_lock:
                        remaining = self._log[seen:]
                    for leftover in remaining:
                        yield f"event: {leftover['event']}\ndata: {json.dumps(leftover['data'])}\n\n"
                    return
                continue

            # Skip if this event was already covered by the replay above
            with self._log_lock:
                current_count = len(self._log)
            if current_count <= seen:
                seen += 1
                continue
            seen += 1

            yield f"event: {item['event']}\ndata: {json.dumps(item['data'])}\n\n"
            if item["event"] in ("job_done", "job_error"):
                break


_jobs: dict[str, JobState] = {}
_lock = threading.Lock()


def _dk(url: str) -> str:
    """Derive a filesystem-safe domain key from a URL."""
    host = url.split("//")[-1].split("/")[0]
    return sanitise_domain(host)


# ── Background worker ──────────────────────────────────────────────────────

def _run_job(job: JobState, config: ScraperConfig) -> None:
    job.status = "running"
    job.emit("job_started", {"job_id": job.job_id, "total": len(job.urls)})

    for url in job.urls:
        dk = _dk(url)
        job.sites[dk]["status"] = "running"
        job.emit("site_started", {"domain": dk, "url": url})

        try:
            crawler = SiteCrawler(seed_url=url, config=config, output_root=OUTPUT_ROOT)

            # Wrap _process_page so we can push per-page SSE events
            _orig = crawler._process_page
            def _wrap(pu, delay, _dk=dk, _job=job):
                r = _orig(pu, delay)
                _job.emit("page_done", {"domain": _dk, "url": pu, "ok": r.get("success", False)})
                return r
            crawler._process_page = _wrap

            summary = crawler.crawl()

            json_path = str(OUTPUT_ROOT / dk / "website_data.json")
            job.sites[dk].update({
                "status": "done",
                "pages_scraped": summary["pages_scraped"],
                "pages_failed": summary["pages_failed"],
                "json_path": json_path,
            })
            job.emit("site_done", {
                "domain": dk,
                "pages_scraped": summary["pages_scraped"],
                "pages_failed": summary["pages_failed"],
            })

        except Exception as exc:
            job.sites[dk].update({"status": "error", "error": str(exc)})
            job.emit("site_error", {"domain": dk, "error": str(exc)})

    job.status = "done"
    job.finished_at = time.time()
    job.emit("job_done", {
        "job_id": job.job_id,
        "elapsed": round(job.finished_at - job.created_at, 1),
    })


# ── Routes ─────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/scrape", methods=["POST"])
def start_scrape():
    body = request.get_json(force=True, silent=True) or {}
    raw: list = body.get("urls", [])

    if not raw:
        return jsonify({"error": "No URLs provided"}), 400

    seen: set[str] = set()
    urls: list[str] = []
    for u in raw:
        u = u.strip()
        if not u:
            continue
        if not u.startswith(("http://", "https://")):
            u = "https://" + u
        n = normalise_url(u)
        if n not in seen:
            seen.add(n)
            urls.append(u)

    if not urls:
        return jsonify({"error": "No valid URLs"}), 400

    opts = body.get("options", {})
    config = ScraperConfig(
        output_dir=str(OUTPUT_ROOT),
        max_pages_per_site=int(opts.get("max_pages", 50)),
        max_workers=int(opts.get("workers", 5)),
        crawl_delay=float(opts.get("delay", 1.0)),
        timeout=int(opts.get("timeout", 15)),
        retries=int(opts.get("retries", 3)),
        respect_robots_txt=bool(opts.get("respect_robots", True)),
        save_html=False,  # JSON only — avoids AV false-positives on HTML ZIPs
    )

    job_id = str(uuid.uuid4())
    job = JobState(job_id=job_id, urls=urls)
    with _lock:
        _jobs[job_id] = job

    threading.Thread(target=_run_job, args=(job, config), daemon=True).start()
    return jsonify({"job_id": job_id, "urls": urls}), 202


@app.route("/api/progress/<job_id>")
def progress(job_id: str):
    with _lock:
        job = _jobs.get(job_id)
    if job is None:
        return jsonify({"error": "Not found"}), 404

    def generate():
        yield f"event: connected\ndata: {json.dumps({'job_id': job_id})}\n\n"
        yield from job.sse_stream()

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/download/<job_id>/<path:domain>")
def download_json(job_id: str, domain: str):
    """
    Serve the combined website_data.json for one domain as a plain .json
    download — no ZIP, no HTML, no folder structure.
    """
    with _lock:
        job = _jobs.get(job_id)
    if job is None:
        return jsonify({"error": "Job not found"}), 404

    site = job.sites.get(domain)
    if not site or not site.get("json_path"):
        return jsonify({"error": "Data not ready yet"}), 404

    json_file = Path(site["json_path"])
    if not json_file.exists():
        return jsonify({"error": "File missing on disk"}), 404

    safe_name = domain.replace("/", "_").replace("..", "") + ".json"
    return send_file(
        json_file,
        mimetype="application/json",
        as_attachment=True,
        download_name=safe_name,
    )


if __name__ == "__main__":
    app.run(debug=True, port=5000, threaded=True)
