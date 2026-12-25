"""Stores thumbnails in SQLite (data/thumbnails.db).

A file is recognized by its name, size and time, not by its folder, so moving it does not make a
new thumbnail necessary.
"""

import sqlite3
import threading
import time
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

from filerepo.core import database
from filerepo.core.database import recovers
from filerepo.core.entries import Entry
from filerepo.core.settings import data_dir

_SCHEMA = """
CREATE TABLE IF NOT EXISTS thumbnails (
    id       INTEGER PRIMARY KEY,
    name     TEXT NOT NULL,
    size     INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    box      INTEGER NOT NULL,  -- The size that was asked for, which the picture may not reach
    used     INTEGER NOT NULL,  -- Day of the last use
    data     BLOB NOT NULL,     -- Empty if no thumbnail could be made
    UNIQUE (name, size, mtime_ns)
);
CREATE INDEX IF NOT EXISTS failures ON thumbnails (id) WHERE length(data) = 0;
"""
_TRIM_EVERY = 100  # Thumbnails to add between checks of the total size


class Thumbnail(NamedTuple):
    data: bytes
    box: int


type _Key = tuple[str, int, int]


def _key(entry: Entry) -> _Key:
    return entry.name, entry.size, entry.mtime_ns


class ThumbnailStore:
    """May be used from any thread."""

    def __init__(self, limit: int, path: Path | None = None) -> None:
        """limit: bytes on disk before thumbnails not used for the longest time are dropped. 0: none."""
        self.path = path or data_dir() / "thumbnails.db"
        self._limit = limit
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = None  # Opened when it is needed
        self._added = 0

    def close(self) -> None:
        with self._lock:
            if self._db:
                self._db.close()

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        """The database, for one thread at a time. Changes also need a transaction."""
        with self._lock:
            if self._db is None:
                self._db = _connect(self.path)
            yield self._db

    def _discard(self) -> None:
        with self._lock:
            if self._db:
                self._db.close()
            self._db = None
            database.delete(self.path)

    @recovers
    def get(self, entry: Entry, box: int) -> Thumbnail | None:
        """The thumbnail, if there is one for this box or a larger one."""
        today = _today()
        with self._open() as db, db:
            row = db.execute(
                "SELECT id, data, box, used FROM thumbnails WHERE name = ? AND size = ? AND mtime_ns = ?",
                _key(entry),
            ).fetchone()
            if row is None or row[2] < box:
                return None
            if row[3] != today:
                db.execute("UPDATE thumbnails SET used = ? WHERE id = ?", (today, row[0]))
            return Thumbnail(row[1], row[2])

    @recovers
    def put(self, entry: Entry, box: int, data: bytes) -> None:
        """Empty data means that this file has no thumbnail."""
        with self._open() as db:
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO thumbnails (name, size, mtime_ns, box, used, data)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (*_key(entry), box, _today(), data),
                )
            self._added += 1
            if self._added >= _TRIM_EVERY:
                self._trim(db)

    @recovers
    def rename(self, entry: Entry, name: str) -> None:
        """Keep the thumbnail of a file that gets another name."""
        with self._open() as db, db:
            db.execute(
                "UPDATE OR REPLACE thumbnails SET name = ? WHERE name = ? AND size = ? AND mtime_ns = ?",
                (name, *_key(entry)),
            )

    @recovers
    def forget_failures(self) -> None:
        with self._open() as db, db:
            db.execute("DELETE FROM thumbnails WHERE length(data) = 0")

    @recovers
    def keep_only(self, entries: Collection[Entry]) -> None:
        """Drop the thumbnails of all other files."""
        wanted = {_key(e) for e in entries}
        with self._open() as db:
            with db:
                rows = db.execute("SELECT id, name, size, mtime_ns FROM thumbnails").fetchall()
                unused = [(r[0],) for r in rows if r[1:] not in wanted]
                db.executemany("DELETE FROM thumbnails WHERE id = ?", unused)
            _shrink(db)

    @recovers
    def clear(self) -> None:
        with self._open() as db:
            with db:
                db.execute("DELETE FROM thumbnails")
            db.execute("VACUUM")  # With nothing left to copy, much faster than _shrink
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()

    @recovers
    def set_limit(self, limit: int) -> None:
        with self._open() as db:
            self._limit = limit
            self._trim(db)

    @recovers
    def usage(self) -> tuple[int, int]:
        """(number of thumbnails, bytes on disk)"""
        with self._open() as db:
            count = db.execute("SELECT count(*) FROM thumbnails WHERE length(data) > 0").fetchone()[0]
            return count, _used_bytes(db)

    def _trim(self, db: sqlite3.Connection) -> None:
        self._added = 0
        if not self._limit or _used_bytes(db) <= self._limit:
            return
        with db:
            # Some more than necessary, so that this does not happen all the time
            excess = _used_bytes(db) - self._limit * 9 // 10
            unused = []
            for row in db.execute("SELECT id, length(data) FROM thumbnails ORDER BY used, id"):
                if excess <= 0:
                    break
                unused.append((row[0],))
                excess -= row[1]
            db.executemany("DELETE FROM thumbnails WHERE id = ?", unused)
        _shrink(db)


def _connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=30, check_same_thread=False)
    try:
        db.execute("PRAGMA auto_vacuum = INCREMENTAL")  # Has to come before the first table
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")
        db.executescript(_SCHEMA)
    except sqlite3.Error:
        db.close()
        raise
    return db


def _used_bytes(db: sqlite3.Connection) -> int:
    def pragma(name: str) -> int:
        return db.execute(f"PRAGMA {name}").fetchone()[0]

    return (pragma("page_count") - pragma("freelist_count")) * pragma("page_size")


def _shrink(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA incremental_vacuum").fetchall()
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()


def _today() -> int:
    return int(time.time() // 86400)
