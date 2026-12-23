"""The commands. All of them connect to the same resident process.

filerepo-mix [name], filerepo-dock [name] and filerepo-grid [name] open the window with this name,
or a new one.
filerepo-tray opens the windows that were open last time, or a Dock window at the very first start.
If FileRepo is running already, it shows the window used last.
"""

import sys


def tray() -> int:
    return _run(None)


def mix() -> int:
    return _run("mix")


def dock() -> int:
    return _run("dock")


def grid() -> int:
    return _run("grid")


def _run(kind: str | None) -> int:
    from filerepo.gui.resident import run

    return run(kind, " ".join(sys.argv[1:]).strip() or None)


if __name__ == "__main__":
    commands = {"tray": tray, "mix": mix, "dock": dock, "grid": grid}
    if len(sys.argv) < 2 or sys.argv[1] not in commands:
        sys.exit("usage: python -m filerepo {tray|mix|dock|grid} [name]")
    sys.exit(commands[sys.argv.pop(1)]())
