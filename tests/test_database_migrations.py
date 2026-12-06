import sqlite3

from newsrank import api


def test_legacy_sqlite_schema_is_upgraded_once_and_persists_data(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE profiles (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL)")
        db.execute("CREATE TABLE clicks (id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT NOT NULL, article_id TEXT NOT NULL, clicked_at TEXT NOT NULL)")
        db.execute("CREATE TABLE impressions (id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, created_at TEXT NOT NULL, source_mode TEXT NOT NULL, ranking_mode TEXT NOT NULL)")
        db.execute("CREATE TABLE impression_items (impression_id TEXT NOT NULL, article_id TEXT NOT NULL, position INTEGER NOT NULL, article_data TEXT NOT NULL, PRIMARY KEY(impression_id, article_id))")
        db.execute("INSERT INTO profiles VALUES ('new', 'New reader', 'Legacy reader')")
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

    assert versions == [1, 2, 3, 4, 5, 6, 7]
    with api.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM event_id_registry").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM schema_migrations WHERE version=3").fetchone()[0] == 1
    assert {"article_data", "event_type"} <= click_columns
    assert "surface" in impression_columns
    assert "publisher_link_available" in item_columns


def test_event_registry_migration_backfills_existing_interactions(tmp_path, monkeypatch):
    path = tmp_path / "version-two.sqlite"
    monkeypatch.setattr(api, "DB_PATH", path)
    with api.connect() as db:
        api._apply_sqlite_migrations(db)
        db.execute("DROP TABLE event_id_registry")
        db.execute("DELETE FROM schema_migrations WHERE version>=3")
        db.execute("INSERT INTO profiles VALUES ('new', 'New reader', 'Migration test')")
        db.execute("INSERT INTO impressions VALUES (?, ?, ?, ?, ?, ?)",
                   ("migration-impression", "new", "2026-12-04T00:00:00+00:00", "test", "test", "for_you"))
        db.execute("INSERT INTO impression_items(impression_id, article_id, position, article_data) VALUES (?, ?, ?, ?)",
                   ("migration-impression", "migration-story", 1, "{}"))
        db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)",
                   ("migration-interaction", "migration-impression", "new", "migration-story", "preview_open", "2026-12-04T00:00:00+00:00", "{}"))
        db.execute("INSERT INTO feedback_events VALUES (?, ?, ?, ?, ?, ?)",
                   ("migration-feedback", "migration-impression", "new", "migration-story", "save", "2026-12-04T00:00:00+00:00"))
        assert api._apply_sqlite_migrations(db) == 7
        rows = db.execute("SELECT event_id, event_kind FROM event_id_registry ORDER BY event_id").fetchall()
        assert [tuple(row) for row in rows] == [
            ("migration-feedback", "feedback"), ("migration-interaction", "interaction")
        ]


def test_orphaned_legacy_reader_data_blocks_migration_without_deleting_it(tmp_path, monkeypatch):
    path = tmp_path / "orphaned.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE profiles (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL)")
        db.execute("CREATE TABLE clicks (id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT NOT NULL, article_id TEXT NOT NULL, clicked_at TEXT NOT NULL)")
        db.execute("INSERT INTO clicks(profile_id, article_id, clicked_at) VALUES ('missing', 'keep-me', '2026-12-04T00:00:00+00:00')")
    monkeypatch.setattr(api, "DB_PATH", path)

    import pytest
    with pytest.raises(RuntimeError, match="Orphaned reader rows"):
        api.initialize_db()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT profile_id, article_id FROM clicks").fetchall() == [("missing", "keep-me")]
        assert db.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] == 0
