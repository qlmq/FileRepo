"""Stores the registered folders and the file list in SQLite.

While running, Repository holds the list in memory. This copy lets the next start show it at once.
A connection is opened per operation, so any thread may use this.
"""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from filerepo.core.entries import Entry
from filerepo.core.settings import data_dir

_SCHEMA = """
CREATE TABLE IF NOT EXISTS roots (path TEXT PRIMARY KEY COLLATE NOCASE) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS entries (
    parent   TEXT NOT NULL COLLATE NOCASE,
    name     TEXT NOT NULL,
    is_dir   INTEGER NOT NULL,
    size     INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    PRIMARY KEY (parent, name)
) WITHOUT ROWID;
"""


class Index:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "index.db"
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def roots(self) -> list[str]:
        with self._connect() as db:
            return [r[0] for r in db.execute("SELECT path FROM roots ORDER BY path")]

    def set_roots(self, roots: Iterable[str]) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM roots")
            db.executemany("INSERT OR IGNORE INTO roots VALUES (?)", [(r,) for r in roots])

    def load(self) -> list[Entry]:
        with self._connect() as db:
            rows = db.execute("SELECT parent, name, is_dir, size, mtime_ns FROM entries")
            return [Entry._make(r) for r in rows]

    def apply(self, removed: Iterable[Entry], updated: Iterable[Entry]) -> None:
        """Save a difference. updated holds both new and changed entries."""
        with self._connect() as db:
            db.executemany(
                "DELETE FROM entries WHERE parent = ? AND name = ?",
                [(e.parent, e.name) for e in removed],
            )
            db.executemany("INSERT OR REPLACE INTO entries VALUES (?, ?, ?, ?, ?)", updated)
