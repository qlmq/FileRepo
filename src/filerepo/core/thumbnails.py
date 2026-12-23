"""Stores thumbnails in SQLite (data/thumbnails.db).

A file is recognized by its name, size and time, not by its folder, so moving it does not make a
new thumbnail necessary.
"""

import sqlite3
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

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
        self._limit = limit
        self._lock = threading.Lock()
        self._added = 0
        self._db = sqlite3.connect(path or data_dir() / "thumbnails.db", timeout=30, check_same_thread=False)
        self._db.execute("PRAGMA auto_vacuum = INCREMENTAL")  # Has to come before the first table
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def get(self, entry: Entry, box: int) -> Thumbnail | None:
        """The thumbnail, if there is one for this box or a larger one."""
        today = _today()
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT id, data, box, used FROM thumbnails WHERE name = ? AND size = ? AND mtime_ns = ?",
                _key(entry),
            ).fetchone()
            if row is None or row[2] < box:
                return None
            if row[3] != today:
                self._db.execute("UPDATE thumbnails SET used = ? WHERE id = ?", (today, row[0]))
            return Thumbnail(row[1], row[2])

    def put(self, entry: Entry, box: int, data: bytes) -> None:
        """Empty data means that this file has no thumbnail."""
        with self._lock:
            with self._db:
                self._db.execute(
                    "INSERT OR REPLACE INTO thumbnails (name, size, mtime_ns, box, used, data)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (*_key(entry), box, _today(), data),
                )
            self._added += 1
            if self._added >= _TRIM_EVERY:
                self._trim()

    def rename(self, entry: Entry, name: str) -> None:
        """Keep the thumbnail of a file that gets another name."""
        with self._lock, self._db:
            self._db.execute(
                "UPDATE OR REPLACE thumbnails SET name = ? WHERE name = ? AND size = ? AND mtime_ns = ?",
                (name, *_key(entry)),
            )

    def forget_failures(self) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM thumbnails WHERE length(data) = 0")

    def keep_only(self, entries: Iterable[Entry]) -> None:
        """Drop the thumbnails of all other files."""
        wanted = {_key(e) for e in entries}
        with self._lock:
            with self._db:
                rows = self._db.execute("SELECT id, name, size, mtime_ns FROM thumbnails").fetchall()
                unused = [(r[0],) for r in rows if r[1:] not in wanted]
                self._db.executemany("DELETE FROM thumbnails WHERE id = ?", unused)
            self._shrink()

    def clear(self) -> None:
        with self._lock:
            with self._db:
                self._db.execute("DELETE FROM thumbnails")
            self._db.execute("VACUUM")  # With nothing left to copy, much faster than _shrink
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()

    def set_limit(self, limit: int) -> None:
        with self._lock:
            self._limit = limit
            self._trim()

    def usage(self) -> tuple[int, int]:
        """(number of thumbnails, bytes on disk)"""
        with self._lock:
            count = self._db.execute("SELECT count(*) FROM thumbnails WHERE length(data) > 0").fetchone()[0]
            return count, self._used_bytes()

    # --- Internal: called with the lock held ---

    def _used_bytes(self) -> int:
        def pragma(name: str) -> int:
            return self._db.execute(f"PRAGMA {name}").fetchone()[0]

        return (pragma("page_count") - pragma("freelist_count")) * pragma("page_size")

    def _trim(self) -> None:
        self._added = 0
        if not self._limit or self._used_bytes() <= self._limit:
            return
        with self._db:
            # Some more than necessary, so that this does not happen all the time
            excess = self._used_bytes() - self._limit * 9 // 10
            unused = []
            for row in self._db.execute("SELECT id, length(data) FROM thumbnails ORDER BY used, id"):
                if excess <= 0:
                    break
                unused.append((row[0],))
                excess -= row[1]
            self._db.executemany("DELETE FROM thumbnails WHERE id = ?", unused)
        self._shrink()

    def _shrink(self) -> None:
        self._db.execute("PRAGMA incremental_vacuum").fetchall()
        self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()


def _today() -> int:
    return int(time.time() // 86400)
