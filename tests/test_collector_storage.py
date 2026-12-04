from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from newsrank import collect_headlines, storage


def test_collector_closes_transactions_during_provider_calls(tmp_path, monkeypatch):
    monkeypatch.delenv("NEWSRANK_DB_BACKEND", raising=False)
    monkeypatch.delenv("NEWSRANK_DATABASE_URL", raising=False)
    open_database = storage.open_database
    open_connections = 0

    @contextmanager
    def tracked(config, **kwargs):
        nonlocal open_connections
        with open_database(config, **kwargs) as db:
            open_connections += 1
            try:
                yield db
            finally:
                open_connections -= 1

    monkeypatch.setattr(storage, "open_database", tracked)

    def fetch(category):
        assert open_connections == 0
        return [{"id": category, "title": "Synthetic story", "url": "https://example.test/story"}]

    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    path = tmp_path / "collector.sqlite"
    assert collect_headlines.collect(path, ["general", "world"], fetch=fetch, now=now) == {
        "general": "ok", "world": "ok"
    }
    assert collect_headlines.read_cache(path, "world", now=now + timedelta(hours=25))["status"] == "stale"
