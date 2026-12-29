from pathlib import Path
from shutil import which

import pytest


@pytest.fixture
def git() -> str:
    executable = which("git")
    if executable is None:
        pytest.fail("Git is required for repository script tests")
    return str(Path(executable).absolute())
