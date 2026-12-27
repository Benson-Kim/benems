"""Changing the rules of a cycle that has already opened: one person proposes, another approves.

Approval judges every application again under the new rules, beside the results the old ones gave, in one step.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.http.etag import IfMatch
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.scholarships.domain.enums import AmendmentState, CycleState, RubricStatus
from apps.scholarships.domain.errors import InvalidTransitionError, SecondPersonRequiredError
from apps.scholarships.models import RubricAmendmentRequest, RubricVersion, ScholarshipCycle
from apps.scholarships.services.cohorts import changes_told, refuse_pending_reviewer
from apps.scholarships.services.context import CYCLE, Caller, finish, has_cycle_conflict, reading, writing
from apps.scholarships.services.cycles import lock_cycle, save_cycle
from apps.scholarships.services.evaluations import reevaluate_cycle, rescore, rules_digest
from apps.scholarships.services.rubrics import Rules, lock_rubrics, refuse_cycle_conflict

MAX_SHOWN = 50


@dataclass(frozen=True, slots=True)
class Amendments:
    has_conflict: bool
    can_manage: bool
    items: list[RubricAmendmentRequest] = field(default_factory=list)


def list_amendments(user: AppUser, cycle_id: uuid.UUID, *, now: datetime) -> Amendments:
    """Closed whole to anyone with a tie to an applicant, since the expected effect tells how applicants stand."""
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        if not ScholarshipCycle.objects.filter(pk=cycle_id).exists():
            raise NotFoundError("Scholarship cycle not found.")
        can_manage = caller.may(Action.SCHOLARSHIP_MANAGE)
        if has_cycle_conflict(cycle_id):
            return Amendments(has_conflict=True, can_manage=can_manage)
        items = list(
            RubricAmendmentRequest.objects.filter(cycle=cycle_id)
            .select_related("base_version")
            .order_by("-proposed_at", "-pk")[:MAX_SHOWN]
        )
        caller.attach_people(items, "proposed_by", "approved_by")
        return Amendments(has_conflict=False, can_manage=can_manage, items=items)


def _rules_in_force(caller: Caller, cycle: ScholarshipCycle) -> RubricVersion:
    if CycleState(cycle.state) == CycleState.DRAFT or cycle.active_rubric_version_id is None:
        raise InvalidTransitionError("Only the rules of a cycle that has opened with rules can be amended.")
    return next(row for row in lock_rubrics(caller, cycle.pk) if row.pk == cycle.active_rubric_version_id)


def propose_amendment(
    user: AppUser,
    cycle_id: uuid.UUID,
    written: Rules,
    *,
    board_justification: str,
    dpia_reference_code: str,
    expected: IfMatch,
    now: datetime,
) -> RubricAmendmentRequest:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        cycle = lock_cycle(caller, cycle_id)
        expected.check(cycle.version)
        refuse_cycle_conflict(cycle_id)
        refuse_pending_reviewer(caller, cycle)
        current = _rules_in_force(caller, cycle)
        if written.digest == current.rules_sha256:
            raise ConflictError("These are the rules already in force.")
        with caller.elevated():
            request = RubricAmendmentRequest.objects.create(
                cycle=cycle,
                base_version=current,
                board_justification=board_justification,
                dpia_reference_code=dpia_reference_code,
                proposed_gates_ast_json=written.gates,
                proposed_parameters_json=list(written.parameters),
                impact_summary_json=changes_told(list(rescore(cycle_id, written.rubric))),
                proposed_by=user,
                proposed_at=now,
            )
        finish(
            caller,
            decision,
            "scholarship.rubric.propose",
            CYCLE,
            cycle_id,
            {"amendment_id": str(request.pk), "base_version_number": current.version_number},
        )
        return request


def _new_version(request: RubricAmendmentRequest, current: RubricVersion, by: AppUser, now: datetime) -> RubricVersion:
    version = RubricVersion(
        cycle_id=request.cycle_id,
        version_number=current.version_number + 1,
        status=RubricStatus.FROZEN.value,
        contributor_user_ids=[str(request.proposed_by_id)],
        dpia_reference_code=request.dpia_reference_code,
        amendment=request,
        created_by=by,
        created_at=now,
        updated_at=now,
        frozen_by=by,
        frozen_at=now,
    )
    gates, parameters = request.proposed_gates_ast_json, request.proposed_parameters_json
    version.set_rules(gates, parameters, rules_digest(gates, parameters))
    return version


def approve_amendment(
    user: AppUser, cycle_id: uuid.UUID, amendment_id: uuid.UUID, *, expected: IfMatch, now: datetime
) -> RubricAmendmentRequest:
    """The cycle stays locked throughout, so no application enters it or moves while all are judged again."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        cycle = lock_cycle(caller, cycle_id)
        refuse_cycle_conflict(cycle_id)
        current = _rules_in_force(caller, cycle)
        with caller.elevated():
            assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "scholarship rubric amendment", step=1)
            request = RubricAmendmentRequest.objects.select_for_update().filter(pk=amendment_id, cycle=cycle_id).first()
        if request is None:
            raise NotFoundError("Amendment not found.")
        expected.check(request.version)
        if request.proposed_by_id == user.pk:
            raise SecondPersonRequiredError("Someone other than the person who proposed this must approve it.")
        if request.state != AmendmentState.PROPOSED.value:
            raise InvalidTransitionError("This amendment has already been approved.")
        if request.base_version_id != current.pk:
            raise ConflictError("Other rules came into force since this was proposed. Propose it again.")
        with caller.elevated():
            request.approve(user, now)
            request.save()
            current.supersede(now)
            current.save()
            version = _new_version(request, current, user, now)
            version.save(force_insert=True)
            cycle.score_by(version, now)
            save_cycle(caller, cycle)
            evaluated = reevaluate_cycle(cycle_id, version, now)
        finish(
            caller,
            decision,
            "scholarship.rubric.amend",
            CYCLE,
            cycle_id,
            {
                "amendment_id": str(request.pk),
                "rubric_id": str(version.pk),
                "rules_sha256": version.rules_sha256,
                "evaluated": evaluated,
            },
        )
        return request
