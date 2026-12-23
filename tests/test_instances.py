import pytest

from filerepo.core.instances import InstanceStore


def test_names_and_persistence(tmp_path):
    store = InstanceStore(tmp_path)
    first, second = store.create("mix"), store.create("mix")
    store.create("dock")
    assert [i.name for i in store.all()] == ["Mix", "Mix 2", "Dock"]

    first.state = {"folders": ["D:\\a"]}
    store.save(first)
    second.name = "Videos"
    store.save(second)

    store = InstanceStore(tmp_path)
    assert [i.name for i in store.all("mix")] == ["Mix", "Videos"]
    assert store.find("mix", "VIDEOS").id == second.id
    assert store.used_folders() == ["D:\\a"]
    with pytest.raises(ValueError):
        store.create("mix", "videos")


def test_deleted_instance_is_not_saved_again(tmp_path):
    store = InstanceStore(tmp_path)
    instance = store.create("mix")
    store.icon_path(instance).write_bytes(b"")
    store.delete(instance)
    store.save(instance)
    assert list(tmp_path.iterdir()) == []


def test_broken_file_is_ignored(tmp_path):
    (tmp_path / "mix-1.json").write_text("{broken")
    assert InstanceStore(tmp_path).all() == []
