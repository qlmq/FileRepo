import ast
import re
from pathlib import Path

import pytest

from filerepo.gui import i18n

SOURCES = Path(i18n.__file__).parent
FIELD = re.compile(r"{\w*}")


def texts_in_code():
    found = set()
    for path in SOURCES.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tr":
                argument = node.args[0]
                assert isinstance(argument, ast.Constant), f"{path}:{node.lineno}: tr() needs a literal"
                found.add(argument.value)
    return found


@pytest.mark.parametrize("code", [c for c in i18n.languages() if c != "en"])
def test_translation_is_complete(code):
    texts = i18n.read(code)
    del texts[i18n.NAME_KEY]
    assert texts.keys() == texts_in_code()
    for source, translation in texts.items():
        assert translation
        assert sorted(FIELD.findall(source)) == sorted(FIELD.findall(translation)), source
