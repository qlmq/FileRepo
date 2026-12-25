"""Path strings: comparing them, case-insensitive like Windows, and reading what the user types."""

import os

import win32api


def from_input(text: str, folder: str) -> str:
    """The absolute path for what the user typed. It may be quoted, contain %variables%, or begin in folder."""
    path = win32api.ExpandEnvironmentStrings(text.strip().strip('"'))
    if len(path) == 2 and path[1] == ":":
        path += "\\"  # "C:" would mean the current folder of drive C
    return os.path.abspath(os.path.join(folder, path))


def join(parent: str, name: str) -> str:
    return parent + name if parent.endswith("\\") else f"{parent}\\{name}"


def same(a: str, b: str) -> bool:
    return a.rstrip("\\").lower() == b.rstrip("\\").lower()


def is_under(path: str, root: str) -> bool:
    """Whether path is root itself or inside it."""
    prefix = root.rstrip("\\").lower() + "\\"
    return (path.rstrip("\\").lower() + "\\").startswith(prefix)


def overlaps(a: str, b: str) -> bool:
    """Whether the folders are the same or one contains the other."""
    return is_under(a, b) or is_under(b, a)


def top_level(roots: list[str]) -> list[str]:
    """Drop folders that are inside another one, so nothing is counted twice. The rest stays in order."""
    kept: list[str] = []
    for root in sorted(roots, key=lambda r: len(r.rstrip("\\"))):
        if not any(is_under(root, k) for k in kept):
            kept.append(root)
    return sorted(kept, key=roots.index)
