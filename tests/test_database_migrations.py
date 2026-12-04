import sqlite3

from newsrank import api


def test_legacy_sqlite_schema_is_upgraded_once_and_persists_data(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE profiles (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL)")
        db.execute("CREATE TABLE clicks (id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT NOT NULL, article_id TEXT NOT NULL, clicked_at TEXT NOT NULL)")
        db.execute("CREATE TABLE impressions (id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, created_at TEXT NOT NULL, source_mode TEXT NOT NULL, ranking_mode TEXT NOT NULL)")
        db.execute("CREATE TABLE impression_items (impression_id TEXT NOT NULL, article_id TEXT NOT NULL, position INTEGER NOT NULL, article_data TEXT NOT NULL, PRIMARY KEY(impression_id, article_id))")
        db.execute("INSERT INTO clicks(profile_id, article_id, clicked_at) VALUES ('new', 'story-1', '2026-12-04T00:00:00+00:00')")
    monkeypatch.setattr(api, "DB_PATH", path)

    api.initialize_db()
    api.initialize_db()
    with api.connect() as db:
        versions = [row[0] for row in db.execute("SELECT version FROM schema_migrations ORDER BY version")]
        click_columns = {row[1] for row in db.execute("PRAGMA table_info(clicks)")}
        impression_columns = {row[1] for row in db.execute("PRAGMA table_info(impressions)")}
        item_columns = {row[1] for row in db.execute("PRAGMA table_info(impression_items)")}
        assert db.execute("SELECT COUNT(*) FROM clicks WHERE article_id='story-1'").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM public_sessions").fetchone()[0] == 0

    assert versions == [1, 2]
    assert {"article_data", "event_type"} <= click_columns
    assert "surface" in impression_columns
    assert "publisher_link_available" in item_columns
