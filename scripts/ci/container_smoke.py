"""Exercise a disposable PostgreSQL-backed API and its restart persistence."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from uuid import uuid4


def request(base: str, path: str, *, method: str = "GET", body=None, cookie: str = ""):
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = f"newsrank_session={cookie}"
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as response:
        return response.status, response.headers, json.loads(response.read())


def wait_ready(base: str) -> dict:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            status, _, body = request(base, "/api/ready")
            if status == 200:
                return body
        except (OSError, urllib.error.URLError, TimeoutError):
            time.sleep(0.5)
    raise RuntimeError("PostgreSQL-backed API did not become ready")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.getenv("NEWSRANK_SMOKE_URL", "http://127.0.0.1:18001"))
    parser.add_argument("--compose-project", default=os.getenv("NEWSRANK_COMPOSE_PROJECT", "newsrank-ci"))
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    ready = wait_ready(base)
    if ready.get("database") != "postgresql" or ready.get("schema_version") != ready.get("expected_schema_version"):
        raise RuntimeError("Readiness did not report the expected PostgreSQL schema")

    status, headers, session = request(base, "/api/session", method="POST", body={})
    if status != 200 or session.get("mode") != "public_demo":
        raise RuntimeError("Public reader session creation failed")
    parsed = SimpleCookie()
    parsed.load(headers.get("Set-Cookie", ""))
    token = parsed.get("newsrank_session")
    if token is None:
        raise RuntimeError("Public reader session cookie was not set")
    token = token.value
    profile_id = session["profile"]["id"]

    query = urllib.parse.urlencode({"profile_id": profile_id, "category": "all", "limit": 3})
    _, _, feed = request(base, f"/api/feed?{query}", cookie=token)
    articles = feed.get("articles", [])
    if not articles:
        raise RuntimeError("Reader feed did not return a story")
    event = {
        "event_id": str(uuid4()),
        "impression_id": feed["impression_id"],
        "profile_id": profile_id,
        "article_id": articles[0]["id"],
        "event_type": "preview_open",
    }
    event_status, _, _ = request(base, "/api/events", method="POST", body=event, cookie=token)
    if event_status != 200:
        raise RuntimeError("Reader preview event was not accepted")
    history_query = urllib.parse.urlencode({"profile_id": profile_id})
    _, _, history = request(base, f"/api/history?{history_query}", cookie=token)
    before_count = len(history.get("entries", []))
    if before_count < 1:
        raise RuntimeError("Reader history did not contain the accepted preview event")

    command = ["docker", "compose", "-p", args.compose_project, "-f", "compose.yaml", "-f", "compose.postgres.yaml", "restart", "api"]
    subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
    after_ready = wait_ready(base)
    _, _, restored_session = request(base, "/api/session", method="POST", cookie=token)
    if restored_session.get("profile", {}).get("id") != profile_id:
        raise RuntimeError("Reader session did not survive the API container restart")
    _, _, restored_history = request(base, f"/api/history?{history_query}", cookie=token)
    after_count = len(restored_history.get("entries", []))
    if after_count < before_count:
        raise RuntimeError("Reader history did not survive the API container restart")

    print(json.dumps({
        "container_smoke": "passed",
        "database": after_ready["database"],
        "schema_version": after_ready["schema_version"],
        "reader_feed_stories": len(articles),
        "history_entries_before_restart": before_count,
        "history_entries_after_restart": after_count,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
