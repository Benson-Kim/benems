from __future__ import annotations

import pytest

from tests.surveys.support import World, new_world


@pytest.fixture
def world(application_role: None, one_transaction_for_several: None) -> World:
    """Every query in the test runs as a role that row-level security applies to."""
    return new_world()
