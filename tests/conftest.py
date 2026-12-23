from pathlib import Path

import pytest

from tests.support import SAMPLE_REPO


@pytest.fixture
def sample_repo() -> Path:
    return SAMPLE_REPO
