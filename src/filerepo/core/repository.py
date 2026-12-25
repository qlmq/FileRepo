"""Holds every file in the registered folders in memory and follows changes on disk.

The resident process creates exactly one, and all windows read from it.
Each drive is scanned on its own thread, so a slow drive does not hold up the others.
"""

import logging
import os
import threading
import time
from collections.abc import Callable, Iterable

import win32con
import win32file

from filerepo.core import paths
from filerepo.core.entries import Entry, iter_dir
from filerepo.core.index import Index
from filerepo.core.scanner import scan_tree
from filerepo.core.watcher import ACTION_ADDED, ACTION_RENAMED_NEW_NAME, FolderWatcher

_log = logging.getLogger(__name__)

_SETTLE = 0.5  # Seconds to wait so that a burst of changes is handled at once
_CHECK_INTERVAL = 60  # How often to retry folders that could not be read
_RESCAN_INTERVAL = 600  # How often to reread drives whose change notifications are unreliable

WATCH_LOST = "Watching was interrupted"

# folder (lower case, no trailing "\") -> name -> Entry
type _Folders = dict[str, dict[str, Entry]]


def _key(folder: str) -> str:
    return folder.rstrip("\\").lower()


def _group(entries: Iterable[Entry]) -> _Folders:
    folders: _Folders = {}
    parent, items = None, {}
    for entry in entries:
        if entry.parent is not parent:  # Entries of one folder are adjacent, so this is usually skipped
            parent = entry.parent
            items = folders.setdefault(_key(parent), {})
        items[entry.name] = entry
    return folders


def is_network(folder: str) -> bool:
    drive = os.path.splitdrive(folder)[0]
    return drive.startswith("\\\\") or win32file.GetDriveType(drive + "\\") == win32con.DRIVE_REMOTE


def reason(error: Exception) -> str:
    """The text for the user. Those from Windows are translated already."""
    return (error.strerror if isinstance(error, OSError) else None) or str(error)


class Repository:
    """Callbacks are called from worker threads. Public methods may be called from any thread."""

    def __init__(
        self,
        index: Index,
        on_files: Callable[[str | None], None] = lambda _: None,
        on_state: Callable[[], None] = lambda: None,
        follow_network: bool = True,
    ) -> None:
        self._index = index
        self._data_dir = str(index.path.parent)
        self._follow_network = follow_network
        self._on_files = on_files  # Files changed in this registered folder (None: anywhere)
        self._on_state = on_state  # A scan started or ended, or errors or registered folders changed
        self._write = threading.Lock()  # Serializes updating and saving the list (take this before _lock)
        self._lock = threading.Lock()  # Guards the variables below. Never hold it for long
        self._roots = index.roots()
        self._active = paths.top_level(self._roots)  # What is actually scanned: no nested folders
        self._folders: _Folders = {}
        self._errors: dict[str, str] = {}
        self._pending: set[str] = set()
        self._last_scan: dict[str, float] = {}
        self._watchers: dict[str, FolderWatcher] = {}
        self._workers: dict[str, _DriveWorker] = {}
        self._closed = threading.Event()

    def start(self) -> None:
        """Load the previous contents, then start watching and scanning."""
        threading.Thread(target=self._run, daemon=True).start()

    def close(self) -> None:
        self._closed.set()
        with self._lock:
            watchers, self._watchers = self._watchers, {}
        for watcher in watchers.values():
            watcher.stop()

    # --- Reading ---

    def roots(self) -> list[str]:
        with self._lock:
            return list(self._roots)

    def files(self, folders: Iterable[str] | None = None) -> list[Entry]:
        """All files below the given folders, or all files there are."""
        wanted = None if folders is None else paths.top_level(list(folders))
        with self._lock:
            # The inner dicts are replaced, never modified, so they can be read without the lock
            groups = [
                items for key, items in self._folders.items()
                if wanted is None or any(paths.is_under(key, w) for w in wanted)
            ]
        return [e for items in groups for e in items.values() if not e.is_dir]

    def covers(self, folder: str) -> bool:
        """Whether the folder is in a registered folder."""
        with self._lock:
            return any(paths.is_under(folder, r) for r in self._active)

    def children(self, folder: str) -> list[Entry]:
        """Direct contents of a folder. Empty if it is not in a registered folder."""
        with self._lock:
            return list(self._folders.get(_key(folder), {}).values())

    def follows(self, folder: str) -> bool:
        """Whether changes in this folder should show up by themselves."""
        return self._follow_network or not is_network(folder)

    def errors(self) -> dict[str, str]:
        with self._lock:
            return dict(self._errors)

    def scanning(self) -> set[str]:
        """The registered folders that are being scanned or waiting for it."""
        with self._lock:
            return set(self._pending)

    # --- Changing ---

    def add_roots(self, folders: Iterable[str]) -> None:
        """Register folders that are not covered by a registered one yet."""
        folders = list(folders)
        self._change_roots(
            lambda roots: roots + [f for f in folders if not any(paths.is_under(f, r) for r in roots)]
        )

    def set_roots(self, folders: Iterable[str]) -> None:
        """Replace the registered folders. Files that are no longer covered leave the index."""
        self._change_roots(lambda _: list(folders))

    def _change_roots(self, change: Callable[[list[str]], list[str]]) -> None:
        with self._write:
            with self._lock:
                before = list(self._roots)
            roots = sorted({os.path.abspath(r) for r in change(before)}, key=str.lower)
            if roots == before:
                return
            self._index.set_roots(roots)
            with self._lock:
                previously_active = self._active
                self._roots = roots
                self._active = paths.top_level(roots)
                gone = [k for k in self._folders if not any(paths.is_under(k, r) for r in self._active)]
                removed = [e for k in gone for e in self._folders.pop(k).values()]
                self._errors = {r: e for r, e in self._errors.items() if r in self._active}
                self._pending &= set(self._active)
                stopped = [self._watchers.pop(r) for r in list(self._watchers) if r not in self._active]
                added = [r for r in self._active if r not in previously_active]
            self._index.apply(removed, [])
        for watcher in stopped:
            watcher.stop()
        self._notify_files(None)
        self._notify_state()
        for root in added:
            self._request_scan(root)

    def set_follow_network(self, follow: bool) -> None:
        """If off, folders on network drives are only read at the start and by rescan."""
        network = [r for r in self.roots() if is_network(r)]
        with self._lock:
            self._follow_network = follow
            stopped = [] if follow else [w for r in network if (w := self._watchers.pop(r, None))]
            if not follow:
                self._errors = {
                    r: e for r, e in self._errors.items() if r not in network or e != WATCH_LOST
                }
        for watcher in stopped:
            watcher.stop()
        if follow:
            self.rescan(network)  # Catches up and starts watching
        self._notify_state()

    def rescan(self, folders: Iterable[str] | None = None) -> None:
        """Rescan everything, or only the registered folders related to the given ones."""
        with self._lock:
            active = list(self._active)
        if folders is not None:
            folders = list(folders)
            active = [r for r in active if any(paths.overlaps(r, f) for f in folders)]
        for root in active:
            self._request_scan(root)

    def refresh(self, folders: Iterable[str], replaced: Iterable[str] = ()) -> None:
        """Reread only the given folders. replaced lists paths to reread with everything below them."""
        by_drive: dict[str, set[str]] = {}
        for folder in folders:
            by_drive.setdefault(os.path.splitdrive(folder)[0].lower(), set()).add(folder)
        replaced = {_key(p) for p in replaced}
        for drive, group in by_drive.items():
            self._worker(drive).refresh(group, replaced)

    # --- Internal: scheduling ---

    def _run(self) -> None:
        try:
            folders = _group(self._index.load())
        except Exception as e:  # It only bridges the time until everything has been scanned
            _log.error("Could not load the index", exc_info=e)
            folders = {}
        with self._lock:
            # Scans or changes to the registered folders that finished first take precedence
            for key, items in folders.items():
                if any(paths.is_under(key, r) for r in self._active):
                    self._folders.setdefault(key, items)
        self._notify_files(None)
        self.rescan()
        while not self._closed.wait(_CHECK_INTERVAL):
            self._check()

    def _check(self) -> None:
        """Periodically reread what change notifications cannot cover."""
        now = time.monotonic()
        with self._lock:
            active = list(self._active)
            failed, watched, last = set(self._errors), set(self._watchers), dict(self._last_scan)
        for root in active:
            if not self.follows(root):
                continue
            unreliable = root not in watched or is_network(root)
            if root in failed or (unreliable and now - last.get(root, 0) > _RESCAN_INTERVAL):
                self._request_scan(root)

    def _worker(self, drive: str) -> _DriveWorker:
        with self._lock:
            if drive not in self._workers:
                self._workers[drive] = _DriveWorker(self)
            return self._workers[drive]

    def _request_scan(self, root: str) -> None:
        with self._lock:
            self._pending.add(root)
        self._worker(os.path.splitdrive(root)[0].lower()).scan(root)
        self._notify_state()

    def _notify_files(self, root: str | None) -> None:
        if not self._closed.is_set():
            self._on_files(root)

    def _notify_state(self) -> None:
        if not self._closed.is_set():
            self._on_state()

    # --- Internal: runs on worker threads ---

    def _scan(self, root: str) -> None:
        changed, error = False, None
        try:
            self._watch(root)  # Watch first, so that changes during the scan are not missed
            entries, unreadable = scan_tree(root)
            new = _group(entries)
            with self._lock:
                gone = [
                    k for k in self._folders
                    if k not in new and paths.is_under(k, root)
                    and not any(paths.is_under(k, u) for u in unreadable)
                ]
            changed = self._commit(root, new, gone)
        except Exception as e:  # A disconnected drive, a failure to save the index, ...
            error = reason(e)
            with self._lock:
                repeated = self._errors.get(root) == error
            if not repeated:  # Folders that cannot be read are retried every minute
                _log.warning("Could not scan %s: %s", root, e, exc_info=not isinstance(e, OSError))
        with self._lock:
            self._pending.discard(root)
            self._last_scan[root] = time.monotonic()
            self._errors.pop(root, None)
            if error and root in self._active:
                self._errors[root] = error
        if changed or error:
            self._notify_files(root)
        self._notify_state()

    def _watch(self, root: str) -> None:
        with self._lock:
            if root in self._watchers or root not in self._active:
                return
        if not self.follows(root):
            return
        try:
            watcher = FolderWatcher(
                root, lambda changes: self._on_changes(root, changes), lambda: self._on_lost(root)
            )
        except OSError:
            return  # Places that cannot be watched are covered by periodic rereading
        wanted = self.follows(root)  # The setting may have changed meanwhile
        with self._lock:
            if wanted and root in self._active and not self._closed.is_set():
                self._watchers[root] = watcher
                return
        watcher.stop()

    def _on_changes(self, root: str, changes: list[tuple[int, str]] | None) -> None:
        if changes is None:
            self._request_scan(root)
            return
        folders, replaced = set(), set()
        for action, name in changes:
            path = paths.join(root, name)
            if paths.is_under(path, self._data_dir):
                continue  # Reacting to our own index being saved would never end
            folders.add(os.path.dirname(path))
            if action in (ACTION_ADDED, ACTION_RENAMED_NEW_NAME):
                replaced.add(path)
        if folders:
            self.refresh(folders, replaced)

    def _on_lost(self, root: str) -> None:
        with self._lock:
            if self._watchers.pop(root, None) and root in self._active:
                self._errors[root] = WATCH_LOST  # _check reconnects
        self._notify_state()

    def _refresh(self, folders: set[str], replaced: set[str]) -> None:
        changed: set[str] = set()
        for folder in sorted(folders, key=len):  # Parents first, so that new folders become known
            root = self._find_root(folder)
            if root is None:
                continue
            try:
                pairs = list(iter_dir(folder))
            except OSError:
                continue  # If the folder is gone, the change to its parent takes care of it
            key = _key(folder)
            with self._lock:
                old = dict(self._folders.get(key, {}))
            new: _Folders = {key: {e.name: e for e, _ in pairs}}
            stale = {_key(e.path) for e in old.values() if e.is_dir and e.name not in new[key]}
            for entry, recurse in pairs:
                path = _key(entry.path)
                if not recurse or (entry.name in old and path not in replaced):
                    continue
                stale.add(path)
                try:
                    new |= _group(scan_tree(entry.path)[0])
                except OSError:
                    pass
            gone = []
            if stale:
                with self._lock:
                    gone = [k for k in self._folders if k not in new and any(paths.is_under(k, s) for s in stale)]
            if self._commit(root, new, gone):
                changed.add(root)
        for root in changed:
            self._notify_files(root)

    def _refresh_failed(self, folders: set[str], error: Exception) -> None:
        """Record an error. _check then rereads everything to recover."""
        _log.error("Could not apply changes", exc_info=error)
        roots = {root for f in folders if (root := self._find_root(f))}
        with self._lock:
            self._errors |= dict.fromkeys(roots, reason(error))
        for root in roots:
            self._notify_files(root)
        self._notify_state()

    def _find_root(self, folder: str) -> str | None:
        """The registered folder a listed folder belongs to, or None (e.g. inside a hidden folder)."""
        with self._lock:
            root = next((r for r in self._active if paths.is_under(folder, r)), None)
            if root is None or paths.same(folder, root):
                return root
            parent, name = os.path.split(folder)
            entry = self._folders.get(_key(parent), {}).get(name)
            return root if entry and entry.is_dir else None

    def _commit(self, root: str, new: _Folders, gone: Iterable[str]) -> bool:
        """Replace the folders in new and drop those in gone. Returns whether any file changed."""
        removed: list[Entry] = []
        updated: list[Entry] = []
        with self._write:
            with self._lock:
                if root not in self._active:
                    return False  # Unregistered while scanning
                for key in gone:
                    removed += self._folders.pop(key, {}).values()
                for key, items in new.items():
                    old = self._folders.get(key, {})
                    if old == items:
                        continue
                    removed += [e for name, e in old.items() if name not in items]
                    updated += [e for name, e in items.items() if old.get(name) != e]
                    self._folders[key] = items
                # NTFS updates folder times late, so differences in folders alone do not count
                changed = any(not e.is_dir for e in (*removed, *updated))
            if removed or updated:
                self._index.apply(removed, updated)
        return changed


class _DriveWorker:
    """Does all the work for one drive, in order, on one thread."""

    def __init__(self, repository: Repository) -> None:
        self._repository = repository
        self._condition = threading.Condition()
        self._scans: set[str] = set()
        self._folders: set[str] = set()
        self._replaced: set[str] = set()
        threading.Thread(target=self._run, daemon=True).start()

    def scan(self, root: str) -> None:
        with self._condition:
            self._scans.add(root)
            self._condition.notify()

    def refresh(self, folders: set[str], replaced: set[str]) -> None:
        with self._condition:
            self._folders |= folders
            self._replaced |= replaced
            self._condition.notify()

    def _run(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._scans or self._folders)
                scans, self._scans = self._scans, set()
            for root in sorted(scans):
                self._repository._scan(root)
            if scans:
                continue
            time.sleep(_SETTLE)
            with self._condition:
                folders, self._folders = self._folders, set()
                replaced, self._replaced = self._replaced, set()
            try:
                self._repository._refresh(folders, replaced)
            except Exception as e:  # If this thread died, changes on this drive would no longer show up
                self._repository._refresh_failed(folders, e)
