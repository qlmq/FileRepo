import os
import tempfile

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # Tests never show windows
_home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # Deleted at the end
os.environ["FILEREPO_HOME"] = _home.name  # or touch the real settings


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "root"
    (root / "sub" / "deep").mkdir(parents=True)
    (root / "a.mp4").write_bytes(b"12345")
    (root / "sub" / "b.txt").write_text("b")
    (root / "sub" / "deep" / "c.MP4").write_text("c")
    return root


@pytest.fixture(scope="session")
def qt_app():
    from filerepo.gui.app import create_app

    app = create_app()
    app.setQuitOnLastWindowClosed(False)
    return app
