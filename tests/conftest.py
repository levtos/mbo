from datetime import UTC, datetime
from pathlib import Path

import pytest


@pytest.fixture
def clock():
    return [datetime(2026, 1, 1, tzinfo=UTC)]


@pytest.fixture
def ics():
    return (Path(__file__).parent / "sample.ics").read_text(encoding="utf-8")
