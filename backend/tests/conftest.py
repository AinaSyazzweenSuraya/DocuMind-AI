"""Shared pytest fixtures. Fixture PDFs live in tests/fixtures."""
from pathlib import Path

import pytest

pytest_plugins = ["tests.fixtures.db"]

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES_DIR
