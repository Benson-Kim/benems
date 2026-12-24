from __future__ import annotations

import pytest
from pytest_django import Settings

from tests.scholarships.support import Office, new_office


@pytest.fixture
def decisions_open(settings: Settings) -> None:
    settings.SCHOLARSHIP_DECISIONS_ENABLED = True


@pytest.fixture
def office(db: None) -> Office:
    return new_office()
