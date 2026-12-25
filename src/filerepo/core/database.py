"""What to do about damaged SQLite files.

Those in data/ only hold what can be made again. So rather than failing, they start again empty.
"""

import functools
import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path

_log = logging.getLogger(__name__)


def recovers[**P, R](method: Callable[P, R]) -> Callable[P, R]:
    """For methods that use a database: if it is damaged, get rid of it and call them once more.

    The object needs the attribute path, and a method _discard that calls delete. When there is no
    database, it has to create one.
    """

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except sqlite3.DatabaseError as e:
            if not _is_damage(e):
                raise
            _log.warning("%s is damaged and starts again empty: %s", self.path, e)
            self._discard()
        return method(self, *args, **kwargs)

    return wrapper


def _is_damage(error: sqlite3.DatabaseError) -> bool:
    """As opposed to a full disk, a locked file and the like."""
    code = getattr(error, "sqlite_errorcode", 0) & 0xFF  # The other bits are details
    return code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def delete(path: Path) -> None:
    """No connection to the database may be open."""
    for suffix in ("-wal", "-shm", ""):
        Path(f"{path}{suffix}").unlink(missing_ok=True)
