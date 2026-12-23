"""GUI instances. Each one is like an app of its own: it has a name and its own settings.

An instance is stored as data/instances/<id>.json, with its icon beside it if it has its own.
It stays there while its window is closed.
"""

import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from filerepo.core.settings import data_dir, read_json, write_json

_KINDS = ("mix", "dock", "grid")


@dataclass
class Instance:
    id: str
    kind: str  # One of _KINDS
    name: str
    last_used: float = 0.0  # When its window was last activated
    # Owned by the window, except for "folders": the folders it needs in the repository
    state: dict[str, Any] = field(default_factory=dict)

    @property
    def folders(self) -> list[str]:
        return self.state.get("folders", [])


class InstanceStore:
    def __init__(self, folder: Path | None = None) -> None:
        self._folder = folder or data_dir() / "instances"
        self._folder.mkdir(parents=True, exist_ok=True)
        self._instances: dict[str, Instance] = {}
        for path in self._folder.glob("*.json"):
            data = read_json(path)
            if data.get("kind") in _KINDS and data.get("name"):
                self._instances[path.stem] = Instance(
                    path.stem, data["kind"], data["name"], data.get("last_used", 0.0), data.get("state", {})
                )

    def all(self, kind: str | None = None) -> list[Instance]:
        found = [i for i in self._instances.values() if kind in (None, i.kind)]
        return sorted(found, key=lambda i: (_KINDS.index(i.kind), i.name.lower()))

    def find(self, kind: str, name: str) -> Instance | None:
        return next((i for i in self.all(kind) if i.name.lower() == name.lower()), None)

    def create(self, kind: str, name: str | None = None) -> Instance:
        """Without a name, pick an unused one such as "Mix 2"."""
        if name is None:
            base = kind.capitalize()
            name, number = base, 1
            while self.find(kind, name):
                number += 1
                name = f"{base} {number}"
        elif self.find(kind, name):
            raise ValueError(f"{kind} instance already exists: {name}")
        instance = Instance(f"{kind}-{uuid.uuid4().hex[:8]}", kind, name, time.time())
        self._instances[instance.id] = instance
        self.save(instance)
        return instance

    def save(self, instance: Instance) -> None:
        if instance.id not in self._instances:
            return  # Deleted
        data = {
            "kind": instance.kind,
            "name": instance.name,
            "last_used": instance.last_used,
            "state": instance.state,
        }
        write_json(self._path(instance), data)

    def delete(self, instance: Instance) -> None:
        self._instances.pop(instance.id, None)
        self._path(instance).unlink(missing_ok=True)
        self.icon_path(instance).unlink(missing_ok=True)

    def used_folders(self) -> list[str]:
        """The folders needed by any instance, whether its window is open or not."""
        return [f for i in self._instances.values() for f in i.folders]

    def icon_path(self, instance: Instance) -> Path:
        """Where the icon of the window is stored. The file exists only if the user has chosen one."""
        return self._folder / f"{instance.id}.ico"

    def _path(self, instance: Instance) -> Path:
        return self._folder / f"{instance.id}.json"
