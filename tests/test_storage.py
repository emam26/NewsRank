"""Synthetic storage checks; real PG requires an explicitly isolated test database."""
import os
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from newsrank.postgres_migrations import MIGRATIONS, migrate_postgresql
from newsrank.storage import DatabaseConfig, _postgres_parameters, open_database


def test_backend_configuration_fails_closed(tmp_path):
    path = tmp_path / "never-created.db"
    assert DatabaseConfig.from_env(path, {}).backend == "sqlite"
    with pytest.raises(ValueError, match="required"):
        DatabaseConfig.from_env(path, {"NEWSRANK_DB_BACKEND": "postgresql"})
    with pytest.raises(ValueError, match="postgresql"):
        DatabaseConfig.from_env(path, {"NEWSRANK_DATABASE_URL": "postgresql://localhost/newsrank_test"})
    with pytest.raises(ValueError, match="explicit"):
        DatabaseConfig.from_env(path, {"NEWSRANK_DB_BACKEND": "postgresql", "NEWSRANK_DATABASE_URL": "sqlite:///bad"})
    config = DatabaseConfig("postgresql", path, "postgresql://user:private-test-secret@localhost/newsrank_test")
    assert "private-test-secret" not in repr(config)
    assert not path.exists()


def test_postgres_parameter_compilation():
    assert _postgres_parameters("SELECT '?' AS literal, ? AS value, '50%' AS label", 1) == (
        "SELECT '?' AS literal, %s AS value, '50%%' AS label"
    )
    assert _postgres_parameters("SELECT 'it''s ?', \"quoted?\", ?", 1) == (
        "SELECT 'it''s ?', \"quoted?\", %s"
    )
    with pytest.raises(ValueError):
        _postgres_parameters("SELECT ? + ?", 1)
    with pytest.raises(ValueError):
        _postgres_parameters("SELECT ? -- comment", 1)


def test_sqlite_transactions_and_row_access(tmp_path):
    config = DatabaseConfig("sqlite", tmp_path / "synthetic.db")
    with open_database(config) as db:
        db.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, value TEXT)")
        db.executemany("INSERT INTO sample VALUES (?, ?)", [(1, "one"), (2, "two")])
        row = db.execute("SELECT id, value FROM sample WHERE id=?", (1,)).fetchone()
        assert row[0] == 1 and row["value"] == "one"
        assert dict(row) == {"id": 1, "value": "one"}
    with pytest.raises(RuntimeError, match="rollback"):
        with open_database(config) as db:
            db.execute("INSERT INTO sample VALUES (?, ?)", (3, "three"))
            raise RuntimeError("rollback")
    with open_database(config) as db:
        assert db.execute("SELECT COUNT(*) FROM sample").fetchone()[0] == 2


@pytest.fixture
def postgres_schema(tmp_path):
    url = os.getenv("NEWSRANK_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set NEWSRANK_TEST_POSTGRES_URL for the isolated PostgreSQL test")
    parsed = urlsplit(url)
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"} or not unquote(parsed.path.lstrip("/")).startswith("newsrank_test"):
        pytest.fail("Use a loopback, dedicated newsrank_test PostgreSQL database")
    config = DatabaseConfig("postgresql", tmp_path / "must-not-exist.db", url)
    # Only a uniquely generated disposable schema is created or removed.
    schema = "newsrank_test_" + uuid4().hex
    with open_database(config) as db:
        db.execute(f'CREATE SCHEMA "{schema}"')
    try:
        yield config, schema
    finally:
        with open_database(config) as db:
            db.execute(f'DROP SCHEMA "{schema}" CASCADE')
        assert not config.sqlite_path.exists()


def test_real_postgres_migration_and_persistence(postgres_schema):
    config, schema = postgres_schema
    with open_database(config) as db:
        db.execute(f'SET LOCAL search_path TO "{schema}"')
        assert migrate_postgresql(db) == 7
        db.execute("INSERT INTO profiles VALUES (?, ?, ?)", ("synthetic", "Reader", "Test only"))
        db.execute("INSERT INTO clicks(profile_id, article_id, clicked_at) VALUES (?, ?, ?)",
                   ("synthetic", "story", "2026-12-04T00:00:00+00:00"))
        row = db.execute("SELECT id, name FROM profiles WHERE id=?", ("synthetic",)).fetchone()
        assert tuple(row) == ("synthetic", "Reader")
        assert dict(row) == {"id": "synthetic", "name": "Reader"}
    with pytest.raises(RuntimeError, match="rollback"):
        with open_database(config) as db:
            db.execute(f'SET LOCAL search_path TO "{schema}"')
            assert migrate_postgresql(db) == 7
            db.execute("INSERT INTO profiles VALUES (?, ?, ?)", ("discard", "Reader", "Rollback"))
            raise RuntimeError("rollback")
    with open_database(config) as db:
        db.execute(f'SET LOCAL search_path TO "{schema}"')
        assert [row[0] for row in db.execute("SELECT version FROM schema_migrations ORDER BY version")] == [1, 2, 3, 4, 5, 6, 7]
        assert db.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM clicks").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM public_sessions").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM collected_headlines").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM event_id_registry").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM collection_leases").fetchone()[0] == 0


def test_real_postgres_foreign_keys(postgres_schema):
    import psycopg

    config, schema = postgres_schema
    with open_database(config) as db:
        db.execute(f'SET LOCAL search_path TO "{schema}"')
        migrate_postgresql(db)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with open_database(config) as db:
            db.execute(f'SET LOCAL search_path TO "{schema}"')
            db.execute("INSERT INTO impression_items(impression_id, article_id, position, article_data) VALUES (?, ?, ?, ?)",
                       ("missing", "story", 1, "{}"))


def test_real_postgres_v2_upgrade_backfills_event_registry(postgres_schema):
    config, schema = postgres_schema
    with open_database(config) as db:
        db.execute(f'SET LOCAL search_path TO "{schema}"')
        db.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        for version in (1, 2):
            for statement in MIGRATIONS[version]:
                db.execute(statement)
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                       (version, "2026-12-04T00:00:00+00:00"))
        db.execute("INSERT INTO profiles VALUES (?, ?, ?)", ("synthetic", "Reader", "Migration test"))
        db.execute("INSERT INTO impressions VALUES (?, ?, ?, ?, ?, ?)",
                   ("migration-impression", "synthetic", "2026-12-04T00:00:00+00:00", "test", "test", "for_you"))
        db.execute("INSERT INTO impression_items(impression_id, article_id, position, article_data) VALUES (?, ?, ?, ?)",
                   ("migration-impression", "migration-story", 1, "{}"))
        db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)",
                   ("migration-interaction", "migration-impression", "synthetic", "migration-story", "preview_open", "2026-12-04T00:00:00+00:00", "{}"))
        db.execute("INSERT INTO feedback_events VALUES (?, ?, ?, ?, ?, ?)",
                   ("migration-feedback", "migration-impression", "synthetic", "migration-story", "save", "2026-12-04T00:00:00+00:00"))
    with open_database(config) as db:
        db.execute(f'SET LOCAL search_path TO "{schema}"')
        assert migrate_postgresql(db) == 7
        rows = db.execute("SELECT event_id, event_kind FROM event_id_registry ORDER BY event_id").fetchall()
        assert [tuple(row) for row in rows] == [
            ("migration-feedback", "feedback"), ("migration-interaction", "interaction")
        ]


def test_real_postgres_orphaned_reader_rows_block_upgrade_without_deletion(postgres_schema):
    config, schema = postgres_schema
    with open_database(config) as db:
        db.execute(f'SET LOCAL search_path TO "{schema}"')
        db.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        for version in (1, 2, 3):
            for statement in MIGRATIONS[version]:
                db.execute(statement)
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                       (version, "2026-12-04T00:00:00+00:00"))
        db.execute("INSERT INTO clicks(profile_id, article_id, clicked_at) VALUES (?, ?, ?)",
                   ("missing-profile", "preserve-this-row", "2026-12-04T00:00:00+00:00"))

    with pytest.raises(RuntimeError, match="Orphaned reader rows"):
        with open_database(config) as db:
            db.execute(f'SET LOCAL search_path TO "{schema}"')
            migrate_postgresql(db)
    with open_database(config) as db:
        db.execute(f'SET LOCAL search_path TO "{schema}"')
        assert db.execute("SELECT profile_id, article_id FROM clicks").fetchall()[0][0:2] == (
            "missing-profile", "preserve-this-row"
        )
        assert db.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 3
