"""Decisions about a mission plan. Each is about one revision and is never changed: a new decision is a new row."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import SensitivityTier
from apps.identity.models import AppUser
from apps.missions.domain.enums import ApprovalCategory, ApprovalOutcome
from apps.missions.domain.errors import ApprovalMissingError
from apps.missions.models import PlanApproval, ProgrammeEvent
from apps.missions.services.context import APPROVAL, Caller, Notice, acting, event_target, finish, hold_caller
from apps.missions.services.events import find_mission
from apps.missions.services.plan import approval_status, compute_programme_digest, hold_programme
from apps.platform.records import VersionGuard

PLAN_DECIDED = "mission.plan.decided"


def may_decide(caller: Caller, mission: ProgrammeEvent, category: ApprovalCategory) -> bool:
    action, sensitivity = _authority(category)
    return caller.may(action, event_target(mission), sensitivity=sensitivity, with_children=True)


def _authority(category: ApprovalCategory) -> tuple[Action, SensitivityTier]:
    if category == ApprovalCategory.SAFEGUARDING:
        return Action.MISSION_APPROVE_SAFEGUARDING, SensitivityTier.SAFEGUARDING
    return Action.MISSION_APPROVE_PLAN, SensitivityTier.STANDARD


def decide_plan(
    user: AppUser,
    mission_id: uuid.UUID,
    category: ApprovalCategory,
    outcome: ApprovalOutcome,
    expected: VersionGuard,
    *,
    now: datetime,
) -> PlanApproval:
    """The caller names the version of the plan they read, so nobody approves a plan that has just changed."""
    action, sensitivity = _authority(category)
    with acting(user, now) as caller:
        seen = find_mission(caller, mission_id)
        decision = caller.authorize(action, event_target(seen), sensitivity=sensitivity, with_children=True)
        hold_caller(caller)
        held = hold_programme(caller, seen, expected)
        held.require_open()
        root = held.root
        with caller.elevated():
            status = next(one for one in approval_status(root) if one.category == category)
            if outcome == ApprovalOutcome.WITHDRAWN and (
                status.current is None or status.current.outcome != ApprovalOutcome.APPROVED
            ):
                raise ApprovalMissingError()
            latest = PlanApproval.objects.filter(event=root, category=category.value).order_by("-decided_at").first()
            approval = PlanApproval.objects.create(
                event=root,
                category=category.value,
                outcome=outcome.value,
                programme_revision=root.programme_revision,
                programme_digest=compute_programme_digest(root.pk),
                decided_by=user,
                # A request can start first and get the lock second; the later decision must still sort last.
                decided_at=max(now, latest.decided_at + timedelta(microseconds=1)) if latest else now,
            )
        finish(
            caller,
            decision,
            "mission.plan.decide",
            APPROVAL,
            approval.pk,
            {
                "event_id": str(root.pk),
                "category": category.value,
                "outcome": outcome.value,
                "revision": root.programme_revision,
            },
            notices=[Notice(PLAN_DECIDED, {"event_id": str(root.pk), "approval_id": str(approval.pk)})],
        )
        return approval
