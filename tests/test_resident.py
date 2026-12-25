"""Opening, closing and remembering windows, and starting again."""

import gc
import weakref

from PySide6.QtNetwork import QLocalSocket

from filerepo.core import settings
from filerepo.gui import resident
from waiting import pause, wait
from windows import open_dock, open_mix


def test_opening_without_a_name(start):
    r = start()
    first = open_mix(r)
    second = open_mix(r)
    assert first.instance.name == "Mix" and second.instance.name == "Mix 2"
    first.close()
    r.open("mix")  # A new one, even though "Mix" is closed
    assert {w.instance.name for w in r._open_windows()} == {"Mix 2", "Mix 3"}
    r.open("mix", "Mix 2")  # Already open: only brought to the front
    assert len(r._open_windows()) == 2


def test_clean_up_keeps_what_closed_windows_use(start, tree, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    r = start()
    window = open_mix(r, tree, other)
    wait(lambda: len(r.repository.roots()) == 2)
    window._folders = [str(tree / "sub")]
    window.close()
    r.clean_up()
    wait(lambda: r.repository.roots() == [str(tree / "sub")])
    assert {e.name for e in r.repository.files()} == {"b.txt", "c.MP4"}


def test_tray_shows_the_windows_open_last_time(start, monkeypatch):
    monkeypatch.setattr(resident, "_REMEMBER_MS", 50)
    r = start()
    r.restore_windows()  # The very first start
    assert [w.instance.name for w in r._open_windows()] == ["Dock"]
    r._open_windows()[0].close()
    r.quit()
    pause(200)

    r = start()
    r.restore_windows()  # Only then
    assert r._open_windows() == []
    r.instances.delete(r.instances.find("dock", "Dock"))
    open_mix(r, name="Closed").close()
    open_mix(r, name="Deleted")
    open_mix(r, name="Videos")
    open_dock(r)
    r.quit()
    pause(200)  # Closing them on exit must not be recorded

    r = start()
    r.instances.delete(r.instances.find("mix", "deleted"))
    r.restore_windows()
    assert [w.instance.name for w in r._open_windows()] == ["Videos", "Dock"]

    # Without a regular exit, too
    r._open_windows()[0].close()
    dock = r._open_windows()[0].instance.id
    wait(lambda: settings.get("open_windows") == [dock])


def test_closing_can_delete_the_instance(start, qt_app):
    settings.put("on_close", "delete")
    r = start()
    first, second, third = (open_mix(r, name=name) for name in ("First", "Second", "Third"))
    first.close()
    wait(lambda: [i.name for i in r.instances.all()] == ["Second", "Third"])
    r._session_ending()  # Windows closes everything when the user signs out
    second.close()
    pause(100)
    assert [i.name for i in r.instances.all()] == ["Second", "Third"]
    r.quit()
    pause(100)
    assert [i.name for i in start().instances.all()] == ["Second", "Third"]


def test_closing_frees_the_memory(start, tree):
    """The process goes on without the window, and lists can be long."""
    r = start()

    def open_and_close():
        mix, (dock, [pane, _]) = open_mix(r, tree), open_dock(r, tree)
        wait(lambda: mix._list.visible_count() == 3 and pane._list.visible_count() == 2)
        lists = [weakref.ref(files._model.listing) for files in (mix._list, pane._list)]
        dock._docks[0].closeDockWidget()  # The other tab stays
        mix.close()
        wait(lambda: not any(files() for files in lists))
        dock.close()
        return weakref.ref(mix), weakref.ref(dock)

    windows = open_and_close()
    wait(lambda: r._windows == {})
    gc.collect()  # Runs by itself sooner or later, but cannot see all references that Qt holds
    assert not any(window() for window in windows)


def test_requests_from_other_processes(start, errors):
    r = start()
    socket = QLocalSocket()
    socket.connectToServer(resident._server_name())
    assert socket.waitForConnected(2000)
    for nonsense in (b"garbage", b"5", b"[[], null]", b'["other", null]', b"[1, 2, 3]"):
        socket.write(nonsense + b"\n")
        socket.flush()
        pause(20)
    assert not errors and not r._open_windows() and not socket.bytesAvailable()
    socket.write(b'["mix", "Videos"]\n')
    wait(lambda: socket.bytesAvailable())
    assert socket.readAll().data() == b"ok\n"
    assert [w.instance.name for w in r._open_windows()] == ["Videos"]


def test_starting_again_shows_the_window_used_last(start):
    def start_again():
        socket = QLocalSocket()
        socket.connectToServer(resident._server_name())
        assert socket.waitForConnected(2000)
        socket.write(b"[null, null]\n")
        wait(lambda: socket.bytesAvailable())
        assert socket.readAll().data() == b"ok\n"

    def use(window):
        window.activateWindow()
        wait(window.isActiveWindow)

    def opened():
        return [w.instance.name for w in r._open_windows()]

    r = start()
    start_again()
    assert opened() == ["Dock"]
    dock, first, second = r._open_windows()[0], open_mix(r, name="1"), open_mix(r, name="2")
    for window in (second, dock, first):
        use(window)
    first.showMinimized()
    start_again()
    assert len(opened()) == 3 and not first.isMinimized()  # Only brought to the front
    use(first)
    for window in (second, first, dock):  # The order of closing does not matter
        window.save()
    use(second)
    r.quit()
    pause(100)

    r = start()  # It is remembered, although no setting of the window has changed
    start_again()
    assert opened() == ["2"]


def test_restarting(start, monkeypatch, errors):
    r = start()
    r.open("mix", "Videos")
    with monkeypatch.context() as patch:
        patch.setattr(r._operations, "is_busy", lambda: True)
        r.restart()
    assert "in progress" in errors.pop() and not r.restarting and len(r._open_windows()) == 1
    next(a for a in r._menu.actions() if a.text() == "Restart FileRepo").trigger()
    assert r.restarting and not r._open_windows()

    r = start()
    assert not r.restarting
    r.restore_windows()
    assert [w.instance.name for w in r._open_windows()] == ["Videos"]
