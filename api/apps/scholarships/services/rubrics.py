"""Writing the rules a cycle is judged by, and opening the cycle with them.

One person or several draft the rules; someone who wrote none of them puts them into force by opening the cycle. After
that they change only through an amendment.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.scholarships.domain import rules
from apps.scholarships.domain.enums import CycleState, RubricStatus
from apps.scholarships.domain.errors import (
    CycleConflictError,
    DuplicateDraftError,
    RubricSettledError,
    SecondPersonRequiredError,
    StaleCaseError,
)
from apps.scholarships.domain.rubric import Rubric
from apps.scholarships.models import RubricVersion, ScholarshipCycle
from apps.scholarships.services.context import CYCLE, Caller, finish, has_cycle_conflict, reading, writing
from apps.scholarships.services.cycles import lock_cycle, save_cycle
from apps.scholarships.services.evaluations import rules_digest

MAX_VERSIONS_SHOWN = 50


@dataclass(frozen=True, slots=True)
class Rules:
    """Rules as someone sent them, already read once so that nothing unsound is ever stored."""

    gates: Mapping[str, Any]
    parameters: Sequence[Mapping[str, Any]]

    def __post_init__(self) -> None:
        Rubric.read(self.gates, self.parameters)

    @property
    def rubric(self) -> Rubric:
        return Rubric.read(self.gates, self.parameters)

    @property
    def digest(self) -> str:
        return rules_digest(self.gates, self.parameters)


@dataclass(frozen=True, slots=True)
class CycleRules:
    cycle: ScholarshipCycle
    versions: list[RubricVersion]
    has_conflict: bool
    can_manage: bool

    def may_open_with(self, version: RubricVersion, user: AppUser) -> bool:
        return (
            self.can_manage
            and not self.has_conflict
            and version.status == RubricStatus.DRAFT.value
            and user.pk not in version.contributors
        )


def refuse_cycle_conflict(cycle_id: uuid.UUID) -> None:
    if has_cycle_conflict(cycle_id):
        raise CycleConflictError()


def lock_rubrics(caller: Caller, cycle_id: uuid.UUID) -> list[RubricVersion]:
    """Every version of a cycle's rules, newest first. The caller holds the cycle."""
    with caller.elevated():
        assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "scholarship rubric")
        return list(RubricVersion.objects.select_for_update().filter(cycle=cycle_id).order_by("-version_number"))


def list_rubrics(user: AppUser, cycle_id: uuid.UUID, *, now: datetime) -> CycleRules:
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        cycle = ScholarshipCycle.objects.filter(pk=cycle_id).first()
        if cycle is None:
            raise NotFoundError("Scholarship cycle not found.")
        return CycleRules(
            cycle,
            list(RubricVersion.objects.filter(cycle=cycle).order_by("-version_number")[:MAX_VERSIONS_SHOWN]),
            has_conflict=has_cycle_conflict(cycle_id),
            can_manage=caller.may(Action.SCHOLARSHIP_MANAGE),
        )


def _check_draftable(cycle: ScholarshipCycle) -> None:
    if CycleState(cycle.state) != CycleState.DRAFT:
        raise RubricSettledError()


def draft_rubric(
    user: AppUser, cycle_id: uuid.UUID, written: Rules, *, dpia_reference_code: str, now: datetime
) -> RubricVersion:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        _check_draftable(lock_cycle(caller, cycle_id))
        existing = lock_rubrics(caller, cycle_id)
        if any(row.status == RubricStatus.DRAFT.value for row in existing):
            raise DuplicateDraftError()
        rubric = RubricVersion(
            cycle_id=cycle_id,
            version_number=existing[0].version_number + 1 if existing else 1,
            contributor_user_ids=[str(user.pk)],
            dpia_reference_code=dpia_reference_code,
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        rubric.set_rules(written.gates, written.parameters, written.digest)
        with caller.elevated():
            rubric.save(force_insert=True)
        finish(
            caller,
            decision,
            "scholarship.rubric.draft",
            CYCLE,
            cycle_id,
            {"rubric_id": str(rubric.pk), "version_number": rubric.version_number},
        )
        return rubric


def edit_draft(
    user: AppUser,
    cycle_id: uuid.UUID,
    written: Rules,
    *,
    dpia_reference_code: str,
    expected: IfMatch,
    now: datetime,
) -> RubricVersion:
    """Whoever edits a draft becomes one of its authors, and so can no longer open the cycle with it."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        _check_draftable(lock_cycle(caller, cycle_id))
        rubric = next((row for row in lock_rubrics(caller, cycle_id) if row.status == RubricStatus.DRAFT.value), None)
        if rubric is None:
            raise NotFoundError("This cycle has no draft of its rules.")
        expected.check(rubric.version)
        rubric.set_rules(written.gates, written.parameters, written.digest)
        rubric.dpia_reference_code = dpia_reference_code
        rubric.edited(user, now)
        with caller.elevated():
            rubric.save()
        finish(
            caller,
            decision,
            "scholarship.rubric.edit",
            CYCLE,
            cycle_id,
            {"rubric_id": str(rubric.pk), "version": rubric.version},
        )
        return rubric


def open_cycle(
    user: AppUser,
    cycle_id: uuid.UUID,
    *,
    rubric_id: uuid.UUID,
    rubric_version: int,
    expected: IfMatch,
    now: datetime,
) -> ScholarshipCycle:
    """``rubric_version`` is the edit the caller read, so nobody puts into force a draft that changed since."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        cycle = lock_cycle(caller, cycle_id)
        expected.check(cycle.version)
        rules.check_first_opening(CycleState(cycle.state))
        refuse_cycle_conflict(cycle_id)
        rubric = next((row for row in lock_rubrics(caller, cycle_id) if row.pk == rubric_id), None)
        if rubric is None:
            raise NotFoundError("These rules are not part of this cycle.")
        if rubric.version != rubric_version:
            raise StaleCaseError("The rules changed since you read them.")
        if user.pk in rubric.contributors:
            raise SecondPersonRequiredError()
        if not rubric.dpia_reference_code:
            raise ValidationError("Record the reference of the data protection assessment before opening.")
        rubric.freeze(user, now)
        with caller.elevated():
            rubric.save()
        cycle.open_with(rubric, user, now)
        save_cycle(caller, cycle)
        finish(
            caller,
            decision,
            "scholarship.cycle.open",
            CYCLE,
            cycle.pk,
            {
                "from_state": CycleState.DRAFT.value,
                "to_state": cycle.state,
                "rubric_id": str(rubric.pk),
                "rules_sha256": rubric.rules_sha256,
            },
        )
        return cycle
