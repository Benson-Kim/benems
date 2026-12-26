"""Opening, closing and setting up scholarship cycles."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from django.db import IntegrityError, transaction

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.domain.text import normalize_label
from apps.platform.http.etag import IfMatch
from apps.platform.records import breaks
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.scholarships.domain import rules
from apps.scholarships.domain.enums import CycleCommand, CycleState, ScoreVisibility
from apps.scholarships.domain.errors import DuplicateCycleError
from apps.scholarships.models import ScholarshipCycle
from apps.scholarships.models.cycles import cycle_label_key
from apps.scholarships.services.context import CYCLE, Caller, finish, writing
from apps.workspaces.models import CommitteeWorkspace

ONE_LABEL = "scholarships_scholarshipcycle_normalized_label_key"
# What applicants are judged by, and who sees how. All of it settles when the cycle opens.
REVIEW_RULES = frozenset(
    {"min_required_reviews", "required_checklist_keys", "owner_committee_id", "score_visibility_policy"}
)


def save_cycle(caller: Caller, cycle: ScholarshipCycle, *, insert: bool = False) -> None:
    try:
        with caller.elevated(), transaction.atomic():
            cycle.save(force_insert=insert)
    except IntegrityError as error:
        if not breaks(error, ONE_LABEL):
            raise
        raise DuplicateCycleError() from None


def lock_cycle(caller: Caller, cycle_id: uuid.UUID) -> ScholarshipCycle:
    with caller.elevated():
        assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, "scholarship cycle")
        cycle = ScholarshipCycle.objects.select_for_update().filter(pk=cycle_id).first()
    if cycle is None:
        raise NotFoundError("Scholarship cycle not found.")
    return cycle


def _check_committee(caller: Caller, committee_id: uuid.UUID | None) -> None:
    if committee_id is None:
        return
    with caller.elevated():
        found = CommitteeWorkspace.objects.filter(
            pk=committee_id, archived_at__isnull=True, is_safeguarding_compartment=False
        ).exists()
    if not found:
        raise ValidationError("Choose a standing committee that does not handle safeguarding.")


def _checklist(keys: list[str]) -> list[str]:
    if len(set(keys)) != len(keys):
        raise ValidationError("List each checklist item once.")
    return keys


def create_cycle(
    user: AppUser,
    *,
    label: str,
    opens_on: date | None,
    closes_on: date | None,
    min_required_reviews: int,
    required_checklist_keys: list[str],
    owner_committee_id: uuid.UUID | None = None,
    score_visibility_policy: ScoreVisibility = ScoreVisibility.BLIND_UNTIL_RECOMMENDATION_SUBMITTED,
    now: datetime,
) -> ScholarshipCycle:
    rules.check_cycle_dates(opens_on, closes_on)
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        _check_committee(caller, owner_committee_id)
        cycle = ScholarshipCycle(
            label=normalize_label(label),
            normalized_label=cycle_label_key(label),
            opens_on=opens_on,
            closes_on=closes_on,
            min_required_reviews=min_required_reviews,
            required_checklist_keys=_checklist(required_checklist_keys),
            owner_committee_id=owner_committee_id,
            score_visibility_policy=score_visibility_policy.value,
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        save_cycle(caller, cycle, insert=True)
        finish(caller, decision, "scholarship.cycle.create", CYCLE, cycle.pk, {"state": cycle.state})
        return cycle


def update_cycle(
    user: AppUser, cycle_id: uuid.UUID, changes: Mapping[str, Any], *, expected: IfMatch, now: datetime
) -> ScholarshipCycle:
    """``changes`` holds only the fields to change: label, dates and, before the cycle opens, its review rules."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        cycle = lock_cycle(caller, cycle_id)
        expected.check(cycle.version)
        if not changes:
            raise ValidationError("Send at least one field to change.")
        if REVIEW_RULES & changes.keys():
            rules.check_review_rules_editable(CycleState(cycle.state))
        _check_committee(caller, changes.get("owner_committee_id"))
        for name, value in changes.items():
            setattr(cycle, name, _checklist(value) if name == "required_checklist_keys" else value)
        if "label" in changes:
            cycle.label = normalize_label(changes["label"])
            cycle.normalized_label = cycle_label_key(changes["label"])
        rules.check_cycle_dates(cycle.opens_on, cycle.closes_on)
        cycle.touch(now)
        save_cycle(caller, cycle)
        finish(caller, decision, "scholarship.cycle.update", CYCLE, cycle.pk, {"fields": sorted(changes)})
        return cycle


def transition_cycle(
    user: AppUser, cycle_id: uuid.UUID, command: CycleCommand, *, expected: IfMatch, now: datetime
) -> ScholarshipCycle:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        cycle = lock_cycle(caller, cycle_id)
        expected.check(cycle.version)
        before = cycle.state
        cycle.move_to(rules.move_cycle(CycleState(before), command), now)
        save_cycle(caller, cycle)
        finish(
            caller,
            decision,
            f"scholarship.cycle.{command.lower()}",
            CYCLE,
            cycle.pk,
            {"from_state": before, "to_state": cycle.state},
        )
        return cycle
