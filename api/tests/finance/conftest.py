from __future__ import annotations

from collections.abc import Iterator

import pytest

from apps.finance.adapters import register_rate_source
from tests.finance.support import FixedRates, Treasury, new_treasury


@pytest.fixture(autouse=True)
def _rates() -> Iterator[None]:
    before = register_rate_source(FixedRates())
    yield
    register_rate_source(before)


@pytest.fixture
def treasury(db: None) -> Treasury:
    return new_treasury()
