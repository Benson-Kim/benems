"""Scholarship awards, from an approval to the end of the award, with every step kept in its history."""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import datetime
from functools import partial
from typing import Any

from django.db.models import Max

from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.legal_holds import lock_for_hold, statutory_hold
from apps.scholarships.domain import rules
from apps.scholarships.domain.enums import ApplicationState, AwardAction, AwardCommand, AwardState
from apps.scholarships.domain.errors import DuplicateAwardError
from apps.scholarships.models import AwardTransition, ScholarshipAward, ScholarshipDecision
from apps.scholarships.services.case_text import reseal, seal
from apps.scholarships.services.context import (
    AWARD,
    Caller,
    LockedCase,
    Notice,
    finish,
    graduate_users,
    lock_case,
    staff_applications,
    staff_awards,
    writing,
)

AWARD_CHANGED = "scholarship.award_changed"


def _record(
    caller: Caller,
    award: ScholarshipAward,
    action: AwardAction,
    from_state: str,
    reason: str,
    related_decision: ScholarshipDecision | None,
) -> None:
    """Add the step that brought the award to its present state. Needs system rights."""
    last = AwardTransition.objects.filter(award=award).aggregate(last=Max("sequence"))["last"] or 0
    AwardTransition.objects.create(
        award=award,
        sequence=last + 1,
        from_state=from_state,
        to_state=award.state,
        action=action.value,
        reason=seal(award.application, reason),
        actor=caller.user,
        related_decision=related_decision,
        created_at=caller.now,
    )


def apply_move(
    caller: Caller,
    award: ScholarshipAward,
    move: rules.AwardMove,
    reason: str,
    related_decision: ScholarshipDecision | None = None,
) -> None:
    """Take a step a rule allowed and record it. The caller holds the award's row."""
    before = award.state
    award.apply(move, caller.now)
    with caller.elevated():
        award.save()
        _record(caller, award, move.action, before, reason, related_decision)


def _lock_records(award_id: uuid.UUID) -> None:
    """Before a step that may place a legal hold on the graduate. An unknown award is refused later."""
    with rls_transaction(SYSTEM_CONTEXT):
        graduate_id = (
            ScholarshipAward.objects.filter(pk=award_id).values_list("application__beneficiary_id", flat=True).first()
        )
        if graduate_id is not None:
            lock_for_hold(SUBJECT_KIND, graduate_id)


@contextmanager
def _keeping_records(caller: Caller, decision: PolicyDecision, award: ScholarshipAward) -> Iterator[None]:
    """An award that has been active is part of the accounts, so its graduate's records outlive a request to erase
    them. A later end date starts a longer hold beside the first."""
    if award.activated_at is None or award.ends_on is None:
        yield
        return
    with statutory_hold(
        caller.user,
        decision,
        SUBJECT_KIND,
        award.application.beneficiary_id,
        "Award records are kept for seven years after the financial year the award ends in.",
        ref_id=f"{award.pk}:{rules.award_year(award.ends_on)}",
        retain_until=rules.award_records_kept_until(award.ends_on),
        now=caller.now,
    ):
        yield


def _lock_award(caller: Caller, award_id: uuid.UUID, expected: IfMatch) -> tuple[LockedCase, ScholarshipAward]:
    application_id = staff_awards(caller).filter(pk=award_id).values_list("application_id", flat=True).first()
    if application_id is None:
        raise NotFoundError("Award not found.")
    case = lock_case(caller, application_id, staff_applications)
    award = case.award()
    if award is None or award.pk != award_id:
        raise NotFoundError("Award not found.")
    expected.check(award.version)
    return case, award


def create_award(
    user: AppUser,
    application_id: uuid.UUID,
    terms: rules.AwardTerms,
    *,
    reason: str,
    expected: IfMatch,
    now: datetime,
) -> ScholarshipAward:
    terms.check()
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        case = lock_case(caller, application_id, staff_applications)
        app = case.application
        expected.check(app.version)
        approval_id = rules.approval_to_award(ApplicationState(app.state), app.effective_decision_id)
        if case.award() is not None:
            raise DuplicateAwardError()
        award = ScholarshipAward(
            application=app,
            effective_decision_id=approval_id,
            starts_on=terms.starts_on,
            ends_on=terms.ends_on,
            amount_minor=terms.amount_minor,
            currency=terms.currency,
            conditions=seal(app, terms.conditions),
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        with caller.elevated():
            approval = app.effective_decision
            award.save(force_insert=True)
            _record(caller, award, AwardAction.CREATE, "", reason, approval)
        case.award_changed()
        finish(
            caller,
            decision,
            "scholarship.award.create",
            AWARD,
            award.pk,
            {"application_id": str(app.pk), "state": award.state},
            application_id=app.pk,
            notices=[Notice(AWARD_CHANGED, person) for person in graduate_users(caller, app.beneficiary_id)],
        )
        return award


def update_award(
    user: AppUser, award_id: uuid.UUID, changes: Mapping[str, Any], *, expected: IfMatch, now: datetime
) -> ScholarshipAward:
    """``changes`` holds only the terms to change; None clears a date or the amount."""
    with writing(user, now, before=partial(_lock_records, award_id) if "ends_on" in changes else None) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        case, award = _lock_award(caller, award_id, expected)
        if "conditions" in changes:
            changes = {**changes, "conditions": reseal(case.application, award.conditions, changes["conditions"])}
        terms = replace(award.terms, **changes)
        if terms == award.terms:
            raise ValidationError("Send at least one term to change.")
        rules.check_award_change(award.facts, terms)
        award.set_terms(terms, now)
        with caller.elevated():
            award.save()
        with _keeping_records(caller, decision, award) if "ends_on" in changes else nullcontext():
            case.award_changed()
            finish(
                caller,
                decision,
                "scholarship.award.update",
                AWARD,
                award.pk,
                {"application_id": str(case.application.pk), "fields": sorted(changes)},
                application_id=case.application.pk,
                notices=[
                    Notice(AWARD_CHANGED, person) for person in graduate_users(caller, case.application.beneficiary_id)
                ],
            )
        return award


def transition_award(
    user: AppUser, award_id: uuid.UUID, command: AwardCommand, *, reason: str, expected: IfMatch, now: datetime
) -> ScholarshipAward:
    is_activation = command == AwardCommand.ACTIVATE
    with writing(user, now, before=partial(_lock_records, award_id) if is_activation else None) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        case, award = _lock_award(caller, award_id, expected)
        before = AwardState(award.state)
        move = rules.move_award(award.facts, command, ApplicationState(case.application.state), now)
        apply_move(caller, award, move, reason)
        with _keeping_records(caller, decision, award) if is_activation else nullcontext():
            case.award_changed()
            finish(
                caller,
                decision,
                f"scholarship.award.{command.lower()}",
                AWARD,
                award.pk,
                {"application_id": str(case.application.pk), "from_state": before.value, "to_state": award.state},
                application_id=case.application.pk,
                notices=[
                    Notice(AWARD_CHANGED, person) for person in graduate_users(caller, case.application.beneficiary_id)
                ],
            )
        return award
