"""Rules of the user that pick parts out of file names with regular expressions."""

import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from filerepo.core.entries import Entry


@dataclass(frozen=True)
class CopyRule:
    name: str = ""
    pattern: str = ""
    extension: bool = False  # Whether the pattern is applied to the extension, too

    def check(self) -> str:
        """What is wrong with the pattern, or an empty string."""
        try:
            re.compile(self.pattern)
        except re.error as e:
            return str(e)
        return ""

    def apply(self, entries: Iterable[Entry]) -> list[list[str]]:
        """What can be copied. Each item has one text per file, without those in which nothing was found.

        The first item has the first text found in every file, the second one the second, and so on.
        With groups, these are the texts of the groups, otherwise those of the whole matches.
        Returns nothing if the pattern is empty or invalid.
        """
        if not self.pattern or self.check():
            return []
        regex = re.compile(self.pattern)
        found: list[list[str]] = []
        for entry in entries:
            text = entry.name if self.extension or entry.is_dir else os.path.splitext(entry.name)[0]
            for position, part in enumerate(_parts(regex, text)):
                if position == len(found):
                    found.append([])
                if part:
                    found[position].append(part)
        unique = dict.fromkeys(tuple(texts) for texts in found if texts)
        return [list(texts) for texts in unique]


def _parts(regex: re.Pattern[str], text: str) -> Iterator[str | None]:
    for match in regex.finditer(text):
        yield from match.groups() if regex.groups else (match.group(),)
