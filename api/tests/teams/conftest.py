from __future__ import annotations

import pytest
from django.db import connection

from tests.teams.support import Team, new_team


@pytest.fixture
def production_database(db: None) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine.")


@pytest.fixture
def team(db: None) -> Team:
    return new_team()
