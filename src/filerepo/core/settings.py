"""Where data is stored, and reading and writing JSON files."""

import json
import os
import threading
from pathlib import Path
from typing import Any

_lock = threading.Lock()  # Windows does not let a file be replaced while another thread reads it


def data_dir() -> Path:
    """Where settings and the index live. Nothing is created outside the project folder."""
    if override := os.environ.get("FILEREPO_HOME"):
        path = Path(override)
    else:
        package = Path(__file__).resolve().parents[1]
        project = package.parents[1]
        path = (project if (project / "pyproject.toml").exists() else package) / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path: Path) -> dict[str, Any]:
    """Return the contents, or {} if the file is missing or broken."""
    try:
        return _read(path)
    except OSError:
        return {}


def _read(path: Path) -> dict[str, Any]:
    """Like read_json, but raises OSError if the file exists and cannot be read now."""
    try:
        data = json.loads(path.read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(path)  # An exit halfway through writing must not corrupt the file


def get(key: str, default: Any = None) -> Any:
    """A setting of the whole app. Those of a window belong to its instance."""
    with _lock:
        return read_json(data_dir() / "settings.json").get(key, default)


def put(key: str, value: Any) -> None:
    path = data_dir() / "settings.json"
    with _lock:
        write_json(path, {**_read(path), key: value})  # Rather fail than lose the other settings
