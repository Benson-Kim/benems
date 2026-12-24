"""What each app checks and moves when a duplicate beneficiary is merged.

An app that keeps rows about a beneficiary registers one step from its AppConfig.ready(). A step moves the
rows that may change and returns their ids; append-only rows stay on the source, where reads of the target
find them. An app whose rows can clash also registers a check, which raises a ConflictError that says what to
settle first. Both run as the system, because a row the approver cannot see must still count and move.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from django.db.models import Model, QuerySet

from apps.beneficiaries.models import Beneficiary

MergeStep = Callable[[Beneficiary, Beneficiary], list[uuid.UUID]]
MergeCheck = Callable[[Beneficiary, Beneficiary], None]
_steps: dict[str, MergeStep] = {}
_checks: dict[str, MergeCheck] = {}


def register_merge_step(name: str, step: MergeStep) -> None:
    _steps[name] = step


def register_merge_check(name: str, check: MergeCheck) -> None:
    _checks[name] = check


def merge_checks() -> list[tuple[str, MergeCheck]]:
    return sorted(_checks.items())


def merge_steps() -> list[tuple[str, MergeStep]]:
    return sorted(_steps.items())


def move[M: Model](rows: QuerySet[M], target: Beneficiary) -> list[uuid.UUID]:
    """Point ``rows`` at ``target`` and return their ids."""
    ids = list(rows.order_by("pk").values_list("pk", flat=True))
    rows.model._default_manager.filter(pk__in=ids).update(beneficiary=target)
    return ids
