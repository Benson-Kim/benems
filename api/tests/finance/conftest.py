from __future__ import annotations

import pytest

from tests.finance.support import Treasury, new_treasury


@pytest.fixture
def treasury(db: None) -> Treasury:
    return new_treasury()
