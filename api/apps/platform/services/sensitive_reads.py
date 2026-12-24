"""The one call every endpoint makes when it is about to return sensitive records.

``guard_sensitive_read`` hands the read to a single guard. Until an app installs one with
``register_sensitive_read_guard`` (from its ready()), the guard does nothing. Call it once per response,
last in the view, inside the view's own transaction and before ``record_audit_event``, with every distinct
record id the response returns. The guard may raise a DomainError to refuse the read: let it propagate.
It receives identifiers and a count only, never names, notes or contents.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

MAX_IDS_PER_READ = 1000


@dataclass(frozen=True, slots=True)
class SensitiveRead:
    actor_id: uuid.UUID
    resource_type: str
    record_ids: tuple[str, ...]
    at: datetime
    # How many people's records the read hands over. More than the ids when one id stands for a file of many.
    records: int


SensitiveReadGuard = Callable[[SensitiveRead], None]


def _ignore(read: SensitiveRead) -> None:
    return None


_guard: SensitiveReadGuard = _ignore


def register_sensitive_read_guard(guard: SensitiveReadGuard | None) -> SensitiveReadGuard:
    """Install ``guard`` (None restores the default) and return the one it replaced."""
    global _guard
    previous = _guard
    _guard = guard or _ignore
    return previous


def guard_sensitive_read(
    *,
    actor_id: uuid.UUID,
    resource_type: str,
    record_ids: Iterable[uuid.UUID | str],
    now: datetime | None = None,
    records: int | None = None,
) -> None:
    if not resource_type:
        raise ValueError("A sensitive read names its resource type.")
    ids = tuple(dict.fromkeys(str(record_id) for record_id in record_ids))
    if len(ids) > MAX_IDS_PER_READ:
        raise ValueError(f"A single read returns at most {MAX_IDS_PER_READ} sensitive records.")
    if records is not None and records < len(ids):
        raise ValueError("A read holds at least one record for each id.")
    _guard(
        SensitiveRead(
            actor_id=actor_id,
            resource_type=resource_type,
            record_ids=ids,
            at=now or timezone.now(),
            records=len(ids) if records is None else records,
        )
    )
