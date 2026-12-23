import subprocess
import sys

CODE = """
import logging, sys, threading
from filerepo.core import log
log.start()
logging.getLogger("x").info("not a problem")
logging.getLogger("x").warning("a problem")
thread = threading.Thread(target=lambda: 1 / 0)
thread.start()
thread.join()
import faulthandler
faulthandler._sigsegv()
"""


def test_errors_threads_and_crashes_are_logged(tmp_path, monkeypatch):
    monkeypatch.setenv("FILEREPO_HOME", str(tmp_path))
    (tmp_path / "errors.log").write_text("old" * 500_000)
    assert subprocess.run([sys.executable, "-c", CODE], capture_output=True).returncode != 0
    text = (tmp_path / "errors.log").read_text("utf-8")
    assert "a problem" in text and "not a problem" not in text
    assert "ZeroDivisionError" in text and "Fatal Python error" in text
    assert "old" not in text and (tmp_path / "errors.old.log").exists()
