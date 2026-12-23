import threading

import pytest
import win32con
import win32file

from filerepo.core import settings


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FILEREPO_HOME", str(tmp_path))
    return tmp_path


def test_other_threads_may_read_while_a_setting_is_saved():
    settings.put("a", 0)
    done, missed = threading.Event(), []

    def read():
        while not done.is_set():
            if settings.get("a") is None:
                missed.append(1)

    threads = [threading.Thread(target=read) for _ in range(4)]
    for thread in threads:
        thread.start()
    try:
        for value in range(100):
            settings.put("a", value)
    finally:
        done.set()
        for thread in threads:
            thread.join()
    assert settings.get("a") == 99 and not missed


def test_settings_survive_a_file_that_cannot_be_read(home, monkeypatch):
    settings.put("a", 1)
    write = settings.write_json
    # As a backup program might do
    handle = win32file.CreateFile(
        str(home / "settings.json"), win32con.GENERIC_READ, 0, None, win32con.OPEN_EXISTING, 0, None
    )

    def write_once_released(path, data):
        handle.Close()
        write(path, data)

    monkeypatch.setattr(settings, "write_json", write_once_released)
    try:
        assert settings.get("a", "default") == "default"
        with pytest.raises(OSError):
            settings.put("b", 2)
    finally:
        handle.Close()
    settings.put("b", 2)
    assert (settings.get("a"), settings.get("b")) == (1, 2)


def test_broken_file_is_replaced(home):
    (home / "settings.json").write_text("{broken")
    assert settings.get("a") is None
    settings.put("a", 1)
    assert settings.get("a") == 1
