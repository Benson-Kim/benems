"""When an export needs a second person: too much personal data at once or in a day, or any sensitive field."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta

from apps.exports.domain.datasets import ALWAYS_APPROVED, Row, Sensitivity

UNAPPROVED_LIMIT = 100
WINDOW = timedelta(hours=24)


def personal_records(rows: Iterable[Row], sensitivity: Sensitivity) -> int:
    """Rows of personal data, where a row about several people counts once for each of them."""
    each_row = 0 if sensitivity is Sensitivity.NONE else 1
    return sum(max(each_row, len(row.subjects)) for row in rows)


def needs_approval(sensitivity: Sensitivity, records: int, already_released: int) -> bool:
    """``already_released`` is what the same person took without approval inside the window. Without personal
    data in this export there is nothing to add up."""
    if sensitivity in ALWAYS_APPROVED:
        return True
    return records > 0 and records + already_released > UNAPPROVED_LIMIT
