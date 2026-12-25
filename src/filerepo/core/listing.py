"""Sorting and filtering a list. Results are lists of indexes into entries."""

import re
from collections.abc import Callable
from datetime import datetime
from enum import IntEnum

from filerepo.core.entries import Entry

_DIGITS = re.compile(r"[0-9]+")


class Column(IntEnum):
    NAME = 0
    SIZE = 1
    MTIME = 2
    FOLDER = 3
    EXT = 4


def natural_key(text: str) -> str:
    """A string for comparison in which "a2" < "a10"."""
    return _DIGITS.sub(lambda m: m[0].zfill(12), text.lower())


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB"):
        value /= 1024
        if value < 1024 or unit == "GB":
            break
    return f"{value:,.1f} {unit}"


def format_mtime(mtime_ns: int) -> str:
    try:
        return datetime.fromtimestamp(mtime_ns / 1e9).strftime("%Y/%m/%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return ""  # Not convertible, e.g. before 1970


def column_text(entry: Entry, column: Column) -> str:
    match column:
        case Column.NAME:
            return entry.name
        case Column.SIZE:
            return "" if entry.is_dir else format_size(entry.size)
        case Column.MTIME:
            return format_mtime(entry.mtime_ns)
        case Column.FOLDER:
            return entry.parent
        case Column.EXT:
            return entry.ext


class Listing:
    """An immutable file list that reuses the sort result of each column."""

    def __init__(
        self, entries: list[Entry], match_path: bool = False, sorting: tuple[Column, bool] = (Column.NAME, False)
    ) -> None:
        """sorting: the column, and whether it is descending, that view will be asked for first.

        That is prepared here, as long lists are created on another thread than the one that shows them.
        """
        self.entries = entries
        self._orders: dict[tuple[Column, bool], list[int]] = {}
        self._haystack = [(e.path if match_path else e.name).lower() for e in entries]
        self._has_dirs = any(e.is_dir for e in entries)
        self._order(*sorting)

    def view(self, column: Column, descending: bool, text: str = "", regex: bool = False) -> list[int]:
        """The order of rows to show. Raises re.error if the regex is invalid."""
        order = self._order(column, descending)
        hay = self._haystack
        if regex and text:
            search = re.compile(text, re.IGNORECASE).search
            return [i for i in order if search(hay[i])]
        for term in text.lower().split():  # Terms separated by spaces are ANDed
            order = [i for i in order if term in hay[i]]
        return order

    def _order(self, column: Column, descending: bool) -> list[int]:
        cached = self._orders.get((column, descending))
        if cached is not None:
            return cached
        order = self._sort(column, descending)
        if self._has_dirs:  # Folders come first whatever the order
            entries = self.entries
            order.sort(key=lambda i: not entries[i].is_dir)
        self._orders[column, descending] = order
        return order

    def _sort(self, column: Column, descending: bool) -> list[int]:
        entries = self.entries
        if column is Column.NAME:
            if descending:
                return self._order(column, False)[::-1]
            return sorted(range(len(entries)), key=[natural_key(e.name) for e in entries].__getitem__)
        by_name = self._order(Column.NAME, False)  # Rows with equal values stay in this order
        if column is Column.FOLDER:
            # There are far fewer folders than files, so sort only those
            files: dict[str, list[int]] = {}
            for i in by_name:
                files.setdefault(entries[i].parent, []).append(i)
            return [i for f in sorted(files, key=natural_key, reverse=descending) for i in files[f]]
        return sorted(by_name, key=[_VALUES[column](e) for e in entries].__getitem__, reverse=descending)


_VALUES: dict[Column, Callable[[Entry], str | int]] = {
    Column.SIZE: lambda e: e.size,
    Column.MTIME: lambda e: e.mtime_ns,
    Column.EXT: lambda e: e.ext,
}
