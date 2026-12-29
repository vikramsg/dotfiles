import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Generator


@pytest.fixture
def socket_directory() -> Generator[Path]:
    # macOS Unix socket paths cannot fit pytest's descriptive per-test directories.
    with tempfile.TemporaryDirectory(prefix="od-") as directory:
        yield Path(directory)
