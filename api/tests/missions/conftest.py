from __future__ import annotations

import pytest
from django.db import connection

from tests.missions.support import Programme, new_programme


@pytest.fixture
def production_database(db: None) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine.")


@pytest.fixture
def programme(db: None) -> Programme:
    return new_programme()
