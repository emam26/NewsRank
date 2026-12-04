import json
import sqlite3
from datetime import datetime, timedelta, timezone

from newsrank.collect_headlines import collect


def test_collection_upsert_failure_and_retention(tmp_path):
    path = tmp_path / "cache.db"
    start = datetime(2026, 12, 4, tzinfo=timezone.utc)
    item = {"id": "1", "url": "https://news.example/1", "title": "Headline", "body": "never stored"}
    assert collect(path, ["general", "general"], fetch=lambda _: [item, item], now=start) == {"general": "ok"}
    assert collect(path, fetch=lambda _: [item], now=start + timedelta(days=1)) == {"general": "ok"}
    def fail(_):
        raise TimeoutError("secret must not be logged")
    assert collect(path, fetch=fail, now=start + timedelta(days=2)) == {"general": "unavailable"}
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT metadata FROM collected_headlines").fetchall()
        assert len(rows) == 1 and "body" not in json.loads(rows[0][0])
        status = db.execute("SELECT last_success, status FROM collection_status").fetchone()
        assert status == ((start + timedelta(days=1)).isoformat(), "unavailable")
    collect(path, fetch=lambda _: [], now=start + timedelta(days=9))
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM collected_headlines").fetchone()[0] == 0
