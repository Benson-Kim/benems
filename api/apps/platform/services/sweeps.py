"""Scheduled work on many records, where one that fails must not hold up the rest."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Iterable

from django.core.management.base import CommandError

logger = logging.getLogger("apps.platform.sweeps")


def run_each[T](item_ids: Iterable[uuid.UUID], work: Callable[[uuid.UUID], T]) -> tuple[list[T], int]:
    """The results, and how many failed. A failed one stays as it was, so the next run tries it again."""
    results: list[T] = []
    failed = 0
    for item_id in item_ids:
        try:
            results.append(work(item_id))
        except Exception:
            logger.exception("Scheduled work failed for one record", extra={"record_id": str(item_id)})
            failed += 1
    return results, failed


def fail_if_any(failed: int) -> None:
    """Called after the report is printed, so the schedule raises an alarm without hiding what was done."""
    if failed:
        raise CommandError(f"{failed} record(s) could not be handled. The log names them; the next run tries again.")
