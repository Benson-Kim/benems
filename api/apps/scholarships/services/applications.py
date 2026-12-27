"""Scholarship applications: entering a cycle, changing a case, moving it on and reopening a decision.

Staff and graduates use the same steps. ``as_graduate`` picks whose records are searched and which rule applies.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db import IntegrityError, transaction

from apps.identity.domain.policy import RULES, Action, PolicyDecision, ScopeRef
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.records import breaks
from apps.scholarships.adapters.graduate_directory import graduate_directory
from apps.scholarships.domain import rules
from apps.scholarships.domain.enums import (
    ApplicationCommand,
    ApplicationSource,
    ApplicationState,
    ChecklistStatus,
    ReconsiderationAwardAction,
    RevisionKind,
)
from apps.scholarships.domain.errors import DuplicateApplicationError
from apps.scholarships.domain.ports import GraduateSnapshot
from apps.scholarships.models import (
    ApplicationChecklistItem,
    ScholarshipApplication,
    ScholarshipRevision,
)
from apps.scholarships.services.awards import AWARD_CHANGED, apply_move
from apps.scholarships.services.case_text import reseal, seal
from apps.scholarships.services.context import (
    APPLICATION,
    Audience,
    Caller,
    LockedCase,
    Notice,
    finish,
    graduate_users,
    linked_people,
    lock_case,
    own_applications,
    own_graduate_ids,
    recused_people,
    share_cycle,
    staff_applications,
    writing,
)
from apps.scholarships.services.evaluations import evaluate_case

# No letters or digits that are easily confused when read out.
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
_CODE_LENGTH = 8
INFORMATION_REQUESTED = "scholarship.information_requested"
ONE_PER_CYCLE = "scholarships_application_one_per_cycle"


@dataclass(frozen=True, slots=True)
class ChecklistChange:
    item_key: str
    status: ChecklistStatus
    evidence_ref: str | None = None


def _reference_code(now: datetime) -> str:
    """Random, so a gap between two codes never hints at a case someone may not see."""
    tail = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))
    return f"{rules.PROGRAMME_CODE}-{rules.programme_date(now).year}-{tail}"


def _audience(as_graduate: bool) -> Audience:
    return own_applications if as_graduate else staff_applications


def _authorize(caller: Caller, as_graduate: bool, graduate_id: uuid.UUID) -> PolicyDecision:
    if as_graduate:
        return caller.authorize(
            Action.PORTAL_SCHOLARSHIP_WRITE, scope=ScopeRef(ScopeType.GRADUATE, scope_id=graduate_id)
        )
    return caller.authorize(Action.SCHOLARSHIP_MANAGE)


def _version_seen(app: ScholarshipApplication, as_graduate: bool) -> int:
    return app.portal_version if as_graduate else app.version


def _recused() -> PermissionDeniedError:
    return PermissionDeniedError(
        "You are recused from this record due to a conflict of interest.",
        details={"policy_id": f"{RULES[Action.SCHOLARSHIP_MANAGE].policy_id}:conflict-recusal"},
    )


def _hold_graduate(graduate_id: uuid.UUID) -> None:
    """For a new case. An erasure locks the record first and the key last, so this takes them in that order."""
    graduate = graduate_directory().hold(graduate_id)
    _require_registered(graduate)
    if graduate is not None and graduate.is_merged:
        raise ValidationError("This record was merged into another one. Use the record that was kept.")


def _require_registered(graduate: GraduateSnapshot | None) -> None:
    if graduate is None or not graduate.is_active:
        raise ValidationError("Choose a registered graduate.")


def _check_enrollment(graduate_id: uuid.UUID, enrollment_id: uuid.UUID | None) -> None:
    if enrollment_id is not None:
        enrollment = graduate_directory().get_enrollment(enrollment_id)
        if enrollment is None or enrollment.graduate_id != graduate_id:
            raise ValidationError("Choose an enrollment that belongs to this graduate.")


def _check_predecessor(
    caller: Caller,
    audience: Audience,
    graduate_id: uuid.UUID,
    predecessor_id: uuid.UUID | None,
    before: datetime,
) -> None:
    """The predecessor was started ``before`` this application. The caller holds its row, so it stays finished."""
    if predecessor_id is None:
        return
    state = (
        audience(caller)
        .filter(pk=predecessor_id, beneficiary=graduate_id, created_at__lt=before)
        .values_list("state", flat=True)
        .first()
    )
    if state is None:
        raise ValidationError("Choose an earlier application by the same graduate.")
    rules.check_predecessor(ApplicationState(state))


def _add_revision(caller: Caller, app: ScholarshipApplication, kind: RevisionKind, summary: str) -> None:
    """Record the application as it now stands, after its own row is saved."""
    with caller.elevated():
        ScholarshipRevision.objects.create(
            application=app,
            revision_number=app.current_revision,
            kind=kind.value,
            is_material=app.current_material_revision == app.current_revision,
            course_label_snapshot=app.course_label,
            summary=seal(app, summary),
            created_by=caller.user,
            created_at=caller.now,
        )


def _refuse_duplicate(caller: Caller, cycle_id: uuid.UUID, graduate_id: uuid.UUID, as_graduate: bool) -> None:
    """One person applies once in a cycle, whichever of their merged records the case is under."""
    person = graduate_directory().person(graduate_id)
    with caller.elevated():
        existing = ScholarshipApplication.objects.filter(
            cycle_id=cycle_id, beneficiary__in=person.record_ids, archived_at__isnull=True
        ).first()
        recused = existing is not None and caller.user.pk in recused_people(existing)
    if recused and not as_graduate:
        # Saying that it exists would tell a recused person about a case they may not see.
        raise _recused()
    if existing is not None:
        raise DuplicateApplicationError()


def create_application(
    user: AppUser,
    *,
    as_graduate: bool,
    cycle_id: uuid.UUID,
    graduate_id: uuid.UUID,
    course_label: str,
    enrollment_id: uuid.UUID | None = None,
    predecessor_id: uuid.UUID | None = None,
    now: datetime,
) -> ScholarshipApplication:
    source = ApplicationSource.PORTAL if as_graduate else ApplicationSource.STAFF_ENTRY
    with writing(user, now) as caller:
        decision = _authorize(caller, as_graduate, graduate_id)
        with caller.elevated():
            if not as_graduate and user.pk in linked_people(graduate_id):
                raise _recused()
            cycle = share_cycle(cycle_id)
        rules.check_can_enter(cycle.facts, source, now)
        _hold_graduate(graduate_id)
        if as_graduate and graduate_id not in own_graduate_ids(caller):
            raise NotFoundError("Your account is not linked to a graduate profile.")
        _check_enrollment(graduate_id, enrollment_id)
        _refuse_duplicate(caller, cycle_id, graduate_id, as_graduate)
        if predecessor_id is not None:
            with caller.elevated():
                # Reopening a decided application waits for this lock, so the link stays to a finished one.
                ScholarshipApplication.objects.select_for_update().filter(pk=predecessor_id).first()
        _check_predecessor(caller, _audience(as_graduate), graduate_id, predecessor_id, now)
        app = ScholarshipApplication(
            reference_code=_reference_code(now),
            cycle=cycle,
            beneficiary_id=graduate_id,
            enrollment_id=enrollment_id,
            source=source.value,
            predecessor_application_id=predecessor_id,
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        app.course_label = seal(app, course_label)
        try:
            with transaction.atomic():
                app.save(force_insert=True)
        except IntegrityError as error:
            if not breaks(error, ONE_PER_CYCLE):
                raise
            raise DuplicateApplicationError() from None
        _add_revision(caller, app, RevisionKind.INITIAL, "Application started.")
        with caller.elevated():
            ApplicationChecklistItem.objects.bulk_create(
                ApplicationChecklistItem(application=app, item_key=key, updated_at=now)
                for key in cycle.required_checklist_keys
            )
        finish(
            caller,
            decision,
            "scholarship.application.create",
            APPLICATION,
            app.pk,
            {"cycle_id": str(cycle_id), "source": source.value},
        )
        return app


def _change_checklist(caller: Caller, app: ScholarshipApplication, changes: list[ChecklistChange]) -> None:
    with caller.elevated():
        items = {item.item_key: item for item in app.checklist_items.all()}
        for change in changes:
            item = items.pop(change.item_key, None)
            if item is None:
                raise ValidationError("Change each item on this application's checklist at most once.")
            evidence = None if change.evidence_ref is None else reseal(app, item.evidence_ref, change.evidence_ref)
            if item.settle(change.status, evidence, caller.user, caller.now):
                item.save()


def revise_application(
    user: AppUser,
    application_id: uuid.UUID,
    changes: Mapping[str, Any],
    *,
    as_graduate: bool,
    summary: str,
    declared_material: bool = False,
    checklist: list[ChecklistChange] | None = None,
    expected: IfMatch,
    now: datetime,
) -> ScholarshipApplication:
    """``changes`` holds only the fields to change: course_label, enrollment_id, predecessor_application_id."""
    if not changes and not checklist and not (as_graduate and declared_material):
        raise ValidationError("Send at least one field to change.")
    if as_graduate and checklist:
        raise ValidationError("Staff keep the checklist.")
    with writing(user, now) as caller:
        audience = _audience(as_graduate)
        case = lock_case(caller, application_id, audience, also=[changes.get("predecessor_application_id")])
        app = case.application
        decision = _authorize(caller, as_graduate, app.beneficiary_id)
        expected.check(_version_seen(app, as_graduate))
        before, before_items = app.facts, case.evidence().checklist
        rules.check_can_revise(before, by_graduate=as_graduate)
        _check_enrollment(app.beneficiary_id, changes.get("enrollment_id"))
        if "predecessor_application_id" in changes and changes["predecessor_application_id"] == app.pk:
            raise ValidationError("An application cannot follow itself.")
        _check_predecessor(
            caller, audience, app.beneficiary_id, changes.get("predecessor_application_id"), app.created_at
        )
        for name, value in changes.items():
            setattr(app, name, reseal(app, app.course_label, value) if name == "course_label" else value)
        if checklist:
            _change_checklist(caller, app, checklist)
        revised = rules.revise(
            before,
            app.facts,
            before_items,
            case.evidence(),
            by_graduate=as_graduate,
            declared_material=declared_material,
        )
        app.move_to(revised.position, now)
        case.save()
        _add_revision(caller, app, RevisionKind.AMENDMENT, summary)
        evaluate_case(case)
        finish(
            caller,
            decision,
            "scholarship.application.revise",
            APPLICATION,
            app.pk,
            {
                "fields": sorted([*changes, *(["checklist"] if checklist else [])]),
                "is_material": revised.is_material,
                "revision": app.current_revision,
                "state": app.state,
            },
        )
        return app


def _withdraw(case: LockedCase, reason: str) -> list[Notice]:
    app, caller = case.application, case.caller
    position = rules.withdraw(app.facts)
    award = case.award()
    app.withdrawal_reason = seal(app, reason)
    app.move_to(position, caller.now)
    case.save()
    move = rules.end_with_withdrawal(award.facts) if award is not None else None
    if award is None or move is None:
        return []
    apply_move(caller, award, move, "The application was withdrawn.")
    return [Notice(AWARD_CHANGED, person) for person in graduate_users(caller, app.beneficiary_id)]


def transition_application(
    user: AppUser,
    application_id: uuid.UUID,
    command: ApplicationCommand,
    *,
    as_graduate: bool,
    reason: str = "",
    declared_material: bool = False,
    expected: IfMatch,
    now: datetime,
) -> ScholarshipApplication:
    """``reason`` is the text the step needs: what is missing, what was received, or why it is withdrawn."""
    if as_graduate and command not in (ApplicationCommand.SUBMIT, ApplicationCommand.WITHDRAW):
        raise ValidationError("Choose to submit or withdraw this application.")
    if command != ApplicationCommand.SUBMIT and not reason:
        raise ValidationError("Give a reason for this step.")
    with writing(user, now) as caller:
        case = lock_case(caller, application_id, _audience(as_graduate))
        app = case.application
        decision = _authorize(caller, as_graduate, app.beneficiary_id)
        expected.check(_version_seen(app, as_graduate))
        before = app.state
        notices: list[Notice] = []
        match command:
            case ApplicationCommand.SUBMIT:
                position = rules.submit(app.facts, case.cycle.facts, case.evidence(), now)
                _require_registered(graduate_directory().get(app.beneficiary_id))
                app.move_to(position, now)
                case.save()
            case ApplicationCommand.REQUEST_INFORMATION:
                app.move_to(rules.request_information(app.facts), now)
                case.save()
                _add_revision(caller, app, RevisionKind.INFORMATION_REQUESTED, reason)
                notices = [
                    Notice(INFORMATION_REQUESTED, person) for person in graduate_users(caller, app.beneficiary_id)
                ]
            case ApplicationCommand.RECORD_INFORMATION:
                app.move_to(rules.record_information(app.facts, case.evidence(), is_material=declared_material), now)
                case.save()
                _add_revision(caller, app, RevisionKind.INFORMATION_RECORDED, reason)
            case ApplicationCommand.WITHDRAW:
                notices = _withdraw(case, reason)
        evaluate_case(case)
        finish(
            caller,
            decision,
            f"scholarship.application.{command.lower()}",
            APPLICATION,
            app.pk,
            {"from_state": before, "to_state": app.state, "revision": app.current_revision},
            application_id=app.pk,
            notices=notices,
        )
        return app


def reconsider_application(
    user: AppUser,
    application_id: uuid.UUID,
    *,
    reason: str,
    award_action: ReconsiderationAwardAction,
    expected: IfMatch,
    now: datetime,
) -> ScholarshipApplication:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_RECONSIDER)
        case = lock_case(caller, application_id, staff_applications)
        app = case.application
        expected.check(app.version)
        award = case.award()
        position = rules.reconsider(app.facts, case.evidence(), award.facts.state if award else None)
        with caller.elevated():
            reopened, reopened_id = app.effective_decision, app.effective_decision_id
        before = app.state
        app.effective_decision = None
        app.move_to(position, now)
        case.save()
        _add_revision(caller, app, RevisionKind.RECONSIDERATION, reason)
        evaluate_case(case)
        notices: list[Notice] = []
        move = rules.hold_for_reconsideration(award.facts, award_action) if award else None
        if award is not None and move is not None:
            apply_move(caller, award, move, "The decision was reopened.", reopened)
            notices = [Notice(AWARD_CHANGED, person) for person in graduate_users(caller, app.beneficiary_id)]
        finish(
            caller,
            decision,
            "scholarship.application.reconsider",
            APPLICATION,
            app.pk,
            {
                "decision_id": str(reopened_id),
                "from_state": before,
                "to_state": app.state,
                "award_state": award.state if award else "",
            },
            application_id=app.pk,
            notices=notices,
        )
        return app
