"""Recursive folder scan."""

from filerepo.core.entries import Entry, iter_dir


def scan_tree(root: str) -> tuple[list[Entry], list[str]]:
    """Return (all entries, unreadable folders). Raises OSError if root itself is unreadable."""
    found: list[Entry] = []
    unreadable: list[str] = []
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            pairs = list(iter_dir(folder))  # Never keep half of a folder that failed midway
        except OSError:
            if folder == root:
                raise
            unreadable.append(folder)
            continue
        for entry, recurse in pairs:
            found.append(entry)
            if recurse:
                stack.append(entry.path)
    return found, unreadable
