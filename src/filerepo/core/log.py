"""The error log, data/errors.log.

Only problems are logged, so the file stays small. Modules write to it through logging.
"""

import faulthandler
import logging
import threading
from pathlib import Path

from filerepo.core.settings import data_dir

_MAX_SIZE = 1_000_000


def path() -> Path:
    return data_dir() / "errors.log"


def start() -> None:
    """Call this once in the resident process."""
    file = path()
    if file.exists() and file.stat().st_size > _MAX_SIZE:
        file.replace(file.with_suffix(".old.log"))
    handler = logging.FileHandler(file, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    # A crash in native code ends the process without any Python exception
    faulthandler.enable(handler.stream)
    threading.excepthook = lambda args: root.error(
        "Unexpected error in a thread", exc_info=(args.exc_type, args.exc_value, args.exc_traceback)
    )
