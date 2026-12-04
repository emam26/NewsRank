"""Shared SQLite / PostgreSQL transaction interface for the API and collector.

Queries must be trusted application SQL; only values may come from users. A
configured PostgreSQL failure never falls back to a local SQLite database.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import urlsplit

_POSTGRES_SLOTS = BoundedSemaphore(8)


@dataclass(frozen=True)
class DatabaseConfig:
    backend: str
    sqlite_path: Path
    database_url: str = field(default="", repr=False)

    def __post_init__(self):
        if self.backend not in {"sqlite", "postgresql"}:
            raise ValueError("NEWSRANK_DB_BACKEND must be sqlite or postgresql")
        if self.backend == "sqlite" and self.database_url:
            raise ValueError("Set NEWSRANK_DB_BACKEND=postgresql to use a database URL")
        if self.backend == "postgresql":
            if not self.database_url:
                raise ValueError("NEWSRANK_DATABASE_URL is required for PostgreSQL")
            try:
                url = urlsplit(self.database_url)
                valid = url.scheme in {"postgresql", "postgres"} and bool(url.hostname and url.path.strip("/"))
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("Use an explicit PostgreSQL database URL")

    @classmethod
    def from_env(cls, sqlite_path: Path, environ=None):
        env = os.environ if environ is None else environ
        return cls(
            backend=env.get("NEWSRANK_DB_BACKEND", "sqlite").strip().lower(),
            sqlite_path=Path(sqlite_path),
            database_url=env.get("NEWSRANK_DATABASE_URL", "").strip(),
        )


class _Row:
    """Match the positional, named and dict(row) access used by sqlite3.Row."""

    def __init__(self, names, values):
        self._names = names
        self._values = tuple(values)
        self._indexes = {name: index for index, name in enumerate(names)}

    def keys(self):
        return list(self._names)

    def __getitem__(self, key):
        if isinstance(key, str):
            return self._values[self._indexes[key]]
        return self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)


def _postgres_row(cursor):
    names = tuple(column.name for column in (cursor.description or ()))
    return lambda values: _Row(names, values)


def _postgres_parameters(statement, count):
    """Translate only positional qmark bind markers in trusted, static SQL.

    Preserve ordinary SQL string literals and quoted identifiers (including
    doubled quotes). Reject comments and dollar quoting outside literals rather
    than attempting to rewrite arbitrary SQL dialects. Query authors must audit
    actual SQL syntax separately. Psycopg binds the parameter values.
    """
    output = []
    quote = None
    index = 0
    markers = 0
    while index < len(statement):
        char = statement[index]
        if quote:
            output.append("%%" if char == "%" and count else char)
            if char == quote:
                if index + 1 < len(statement) and statement[index + 1] == quote:
                    output.append(quote)
                    index += 1
                else:
                    quote = None
        elif char in ("'", '"'):
            quote = char
            output.append(char)
        elif statement.startswith("--", index) or statement.startswith("/*", index) or char == "$":
            raise ValueError("Unsupported syntax in portable SQL")
        elif char == "?":
            markers += 1
            output.append("%s")
        else:
            output.append("%%" if char == "%" and count else char)
        index += 1
    if quote or markers != count:
        raise ValueError("SQL parameter count or quoting mismatch")
    return "".join(output)


class Connection:
    """Small common connection interface; context owner controls transactions."""

    def __init__(self, backend, raw):
        self.backend = backend
        self._raw = raw

    def execute(self, statement, params=()):
        values = tuple(params)
        if self.backend == "postgresql":
            statement = _postgres_parameters(statement, len(values))
        return self._raw.execute(statement, values) if values else self._raw.execute(statement)

    def executemany(self, statement, params):
        rows = [tuple(row) for row in params]
        if self.backend == "sqlite":
            return self._raw.executemany(statement, rows)
        cursor = self._raw.cursor()
        if rows:
            width = len(rows[0])
            if any(len(row) != width for row in rows):
                cursor.close()
                raise ValueError("Inconsistent parameter counts")
            cursor.executemany(_postgres_parameters(statement, width), rows)
        return cursor


@contextmanager
def open_database(config: DatabaseConfig, *, write=False):
    """Open one bounded transaction, commit on success, roll back on error.

    PostgreSQL has a process-local cap of eight concurrent connections. This is
    not a connection pool; deployment still requires a measured worker budget.
    For SQLite, write=True reserves the writer slot before application queries;
    read transactions remain deferred. No PostgreSQL failure falls back to SQLite.
    """
    if config.backend == "sqlite":
        config.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(config.sqlite_path, timeout=10)) as raw:
            raw.row_factory = sqlite3.Row
            raw.execute("PRAGMA foreign_keys = ON")
            with raw:
                raw.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield Connection("sqlite", raw)
        return

    if not _POSTGRES_SLOTS.acquire(timeout=5):
        raise TimeoutError("PostgreSQL connection budget exhausted")
    try:
        import psycopg

        with psycopg.connect(config.database_url, connect_timeout=5, row_factory=_postgres_row) as raw:
            raw.execute("SET LOCAL statement_timeout = '15000ms'")
            raw.execute("SET LOCAL lock_timeout = '5000ms'")
            yield Connection("postgresql", raw)
    finally:
        _POSTGRES_SLOTS.release()
