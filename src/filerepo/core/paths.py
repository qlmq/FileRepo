"""Comparing path strings. Case-insensitive, like Windows."""

import os


def normalize(path: str) -> str:
    """Turn a path typed by the user into an absolute path, expanding variables and quotes."""
    path = os.path.expandvars(path.strip().strip('"'))
    if len(path) == 2 and path[1] == ":":
        path += "\\"  # "C:" would mean the current folder of drive C
    return os.path.abspath(path)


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
