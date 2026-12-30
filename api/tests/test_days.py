from __future__ import annotations

from datetime import date

import pytest

from apps.platform.domain.days import day_text


@pytest.mark.parametrize(
    ("day", "said"),
    [(date(2027, 9, 5), "05 Sept 2027"), (date(2026, 12, 30), "30 Dec 2026"), (date(2027, 1, 1), "01 Jan 2027")],
)
def test_a_day_reads_the_way_the_pages_write_it(day: date, said: str) -> None:
    assert day_text(day) == said
