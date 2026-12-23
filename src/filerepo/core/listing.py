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

    def __init__(self, entries: list[Entry], match_path: bool = False) -> None:
        self.entries = entries
        self._orders: dict[tuple[Column, bool], list[int]] = {}
        self._haystack = [(e.path if match_path else e.name).lower() for e in entries]
        self._has_dirs = any(e.is_dir for e in entries)
        # Do the slow name comparison here, on the worker thread
        self._order(Column.NAME, False)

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
        # A stable sort on top of the name order keeps rows with equal values in name order
        base = range(len(self.entries)) if column is Column.NAME else self._order(Column.NAME, False)
        keys = list(map(_SORT_KEYS[column], self.entries))
        order = sorted(base, key=keys.__getitem__, reverse=descending)
        if self._has_dirs:  # Folders come first whatever the order
            entries = self.entries
            order.sort(key=lambda i: not entries[i].is_dir)
        self._orders[column, descending] = order
        return order


_SORT_KEYS: dict[Column, Callable[[Entry], str | int]] = {
    Column.NAME: lambda e: natural_key(e.name),
    Column.SIZE: lambda e: e.size,
    Column.MTIME: lambda e: e.mtime_ns,
    Column.FOLDER: lambda e: natural_key(e.parent),
    Column.EXT: lambda e: e.ext,
}
