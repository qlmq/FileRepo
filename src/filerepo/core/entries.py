"""Entry (one file or folder) and reading a folder."""

import os
import stat
from collections.abc import Iterator
from typing import NamedTuple

from filerepo.core import paths

_HIDDEN = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM


class Entry(NamedTuple):
    parent: str
    name: str
    is_dir: bool
    size: int
    mtime_ns: int

    @property
    def path(self) -> str:
        return paths.join(self.parent, self.name)

    @property
    def ext(self) -> str:
        """Lower-case extension without the dot. Empty for folders."""
        return "" if self.is_dir else os.path.splitext(self.name)[1][1:].lower()


def iter_dir(path: str, show_hidden: bool = False) -> Iterator[tuple[Entry, bool]]:
    """Yield (entry, whether to recurse). Links and junctions are not recursed into: they can loop."""
    with os.scandir(path) as it:
        for e in it:
            # On Windows this uses data from the directory listing, so it costs no extra I/O
            st = e.stat(follow_symlinks=False)
            if not show_hidden and st.st_file_attributes & _HIDDEN:
                continue
            try:
                is_dir = e.is_dir()
            except OSError:  # A link that leads nowhere must not make the whole folder unreadable
                is_dir = False
            entry = Entry(path, e.name, is_dir, 0 if is_dir else st.st_size, st.st_mtime_ns)
            yield entry, is_dir and not e.is_symlink() and not e.is_junction()


def read_dir(path: str, show_hidden: bool = False) -> list[Entry]:
    return [entry for entry, _ in iter_dir(path, show_hidden)]
