import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "geared_actuator"


@pytest.fixture
def example_copy(tmp_path):
    """example_copy((file, old, new), ...) copies the example with these edits. Exports keep their time stamps."""
    def copy(*edits: tuple[str, str, str]) -> Path:
        folder = tmp_path / "geared_actuator"
        shutil.copytree(EXAMPLE, folder, ignore=shutil.ignore_patterns("out", "__pycache__"))
        for file, old, new in edits:
            text = (folder / file).read_text(encoding="utf-8")
            assert text.count(old) == 1, old
            (folder / file).write_text(text.replace(old, new), encoding="utf-8")
        return folder
    return copy


@pytest.fixture(scope="session")
def actuator():
    """The assembly module of the example."""
    pytest.importorskip("cadquery")
    from mechkit.verify import _load_module
    yield _load_module(str(EXAMPLE / "assembly.py"))
    sys.modules.pop("assembly", None)
