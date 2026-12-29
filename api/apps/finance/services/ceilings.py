"""Changes to what a line may spend after its budget was ratified: a little over its ceiling, or money moved to it."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import Q

from apps.finance.domain import budget_governance as governance
from apps.finance.domain import rules
from apps.finance.domain.budget_governance import OverrideStatus, VirementStatus, VirementTier
from apps.finance.models import Budget, BudgetLine, BudgetVarianceOverrideApproval, BudgetVirement
from apps.finance.services.budget_context import (
    APPROVERS,
    OVERRIDE,
    VIREMENT,
    as_treasurer,
    changing,
    found,
    lock_budgets,
    lock_change,
    lock_line,
    lock_lines,
    of_own_committees,
    open_lines,
    open_virements,
    require_office,
    require_second_person,
    use_motion,
)
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.custody import require_still_trusted
from apps.platform.domain.errors import ConflictError, PermissionDeniedError, ValidationError
from apps.platform.records import VersionGuard
from apps.workspaces.domain.offices import Office
from apps.workspaces.domain.sharing import LinkKind, LinkStatus, ResourceType
from apps.workspaces.models import CommitteeMotion, CommitteeWorkspace, CrossCommitteeCollaborationLink
from apps.workspaces.services.locks import Caller, hold_working, hold_workspaces, reading, require_working

LINE_WHAT = "Budget line"
OVERRIDE_WHAT = "Override"
VIREMENT_WHAT = "Virement"
NEEDS_A_MOTION = "This move needs a motion the committee adopted. Choose the motion that authorizes it."


# --- Passing a ceiling ----------------------------------------------------------------------------


def request_override(
    user: AppUser, line_id: uuid.UUID, *, amount_minor: int, reason: str, now: datetime
) -> BudgetVarianceOverrideApproval:
    rules.check_amount(amount_minor)
    with changing(user, now) as caller:
        seen = found(open_lines(caller).select_related("budget"), line_id, LINE_WHAT)
        workspace, decision = as_treasurer(caller, seen.budget.workspace_id)
        hold_working(caller, workspace.pk)
        with caller.elevated():
            budget, line = lock_line(seen.budget_id, line_id)
            budget.require_spendable(now)
            governance.check_override(line.figures, amount_minor)
            override = BudgetVarianceOverrideApproval.objects.create(
                budget_line=line,
                amount_minor=amount_minor,
                reason=reason.strip(),
                requested_by=caller.user,
                created_at=now,
                updated_at=now,
            )
        caller.finish(
            decision,
            "finance.override.request",
            OVERRIDE,
            override.pk,
            workspace,
            {"line_id": str(line.pk), "amount_minor": amount_minor},
        )
        return override


def _find_override(caller: Caller, override_id: uuid.UUID) -> BudgetVarianceOverrideApproval:
    rows = BudgetVarianceOverrideApproval.objects.filter(of_own_committees(caller, "budget_line__budget__workspace"))
    return found(rows.select_related("budget_line__budget"), override_id, OVERRIDE_WHAT)


def approve_override(
    user: AppUser, override_id: uuid.UUID, motion_id: uuid.UUID | None, *, expected: VersionGuard, now: datetime
) -> BudgetVarianceOverrideApproval:
    with reading(user, now) as reader:
        requested_by = _find_override(reader, override_id).requested_by_id
    with changing(user, now, people=[requested_by]) as caller:
        seen = _find_override(caller, override_id)
        workspace = caller.own_workspace(seen.budget_line.budget.workspace_id)
        decision = require_office(caller, Action.FINANCE_BUDGET_APPROVE, workspace, *APPROVERS)
        hold_working(caller, workspace.pk)
        with caller.elevated():
            motion = use_motion(workspace, motion_id) if motion_id is not None else None
            override = lock_change(BudgetVarianceOverrideApproval, override_id, OVERRIDE_WHAT)
            expected.check(override.version)
            require_second_person(caller, workspace, override.requested_by_id)
            budget, line = lock_line(seen.budget_line.budget_id, override.budget_line_id)
            budget.require_spendable(now)
            if override.status == OverrideStatus.REQUESTED:
                line.allow_override(override.amount_minor, now)
            override.approve(caller.user, motion, now)
        caller.finish(
            decision,
            "finance.override.approve",
            OVERRIDE,
            override.pk,
            workspace,
            {"line_id": str(line.pk), "amount_minor": override.amount_minor, "motion_id": str(motion_id or "")},
        )
        return override


# --- Moving money between lines -------------------------------------------------------------------


def propose_virement(
    user: AppUser,
    *,
    source_line_id: uuid.UUID,
    target_line_id: uuid.UUID,
    amount_minor: int,
    reason: str,
    now: datetime,
) -> BudgetVirement:
    """The target may belong to another committee that shares its budget with this one."""
    rules.check_amount(amount_minor)
    if source_line_id == target_line_id:
        raise ValidationError("Choose two different lines.")
    with changing(user, now) as caller:
        rows = open_lines(caller).select_related("budget")
        source = found(rows, source_line_id, LINE_WHAT)
        target = found(rows, target_line_id, LINE_WHAT)
        workspace, decision = as_treasurer(caller, source.budget.workspace_id)
        if source.currency != target.currency:
            raise ValidationError("Money moves only between lines in the same currency.")
        hold_working(caller, workspace.pk)
        for line in (source, target):
            line.budget.require_spendable(now)
        governance.after_virement(source.figures, target.figures, amount_minor)
        with caller.elevated():
            virement = BudgetVirement.objects.create(
                source_line=source,
                target_line=target,
                source_workspace_id=source.budget.workspace_id,
                target_workspace_id=target.budget.workspace_id,
                amount_minor=amount_minor,
                reason=reason.strip(),
                tier=_tier(source, source.budget, target.budget, amount_minor).value,
                proposed_by=caller.user,
                created_at=now,
                updated_at=now,
            )
        caller.finish(decision, "finance.virement.propose", VIREMENT, virement.pk, workspace, _amounts(virement))
        return virement


def _tier(source: BudgetLine, giving: Budget, receiving: Budget, amount_minor: int) -> VirementTier:
    return governance.virement_tier(
        same_committee=giving.workspace_id == receiving.workspace_id,
        source=source.figures,
        amount_minor=amount_minor,
        minor_virement_max_minor=giving.minor_virement_max_minor,
    )


def _amounts(virement: BudgetVirement) -> dict[str, object]:
    return {
        "source_line_id": str(virement.source_line_id),
        "target_line_id": str(virement.target_line_id),
        "amount_minor": virement.amount_minor,
        "tier": virement.tier,
    }


def approve_virement(
    user: AppUser, virement_id: uuid.UUID, motion_id: uuid.UUID | None, *, expected: VersionGuard, now: datetime
) -> BudgetVirement:
    """The next agreement a move is waiting for: the chair of the committee that gives the money up, and then, between
    two committees, the chair of the one that receives it."""
    with reading(user, now) as reader:
        seen = found(open_virements(reader), virement_id, VIREMENT_WHAT)
    with changing(user, now, people=(seen.proposed_by_id, seen.approved_by_id)) as caller:
        found(open_virements(caller), virement_id, VIREMENT_WHAT)
        is_first = seen.status != VirementStatus.SOURCE_APPROVED
        own = caller.own_workspace(seen.source_workspace_id if is_first else seen.target_workspace_id)
        decision = require_office(caller, Action.FINANCE_BUDGET_APPROVE, own, Office.CHAIR)
        for workspace in hold_workspaces(caller, seen.source_workspace_id, seen.target_workspace_id).values():
            require_working(workspace, now)
        with caller.elevated():
            motion = use_motion(own, motion_id) if motion_id is not None and is_first else None
            virement = lock_change(BudgetVirement, virement_id, VIREMENT_WHAT)
            expected.check(virement.version)
            _require_next_person(caller, own, virement)
            source, target = _lock_both(virement, now)
            # Refused now rather than after the other committee was asked.
            governance.after_virement(source.figures, target.figures, virement.amount_minor)
            if is_first:
                _agree(caller, virement, source, target, motion)
            else:
                if motion_id is not None:
                    raise ValidationError("Accepting this move takes no motion of your own.")
                virement.accept(caller.user, _working_link(virement, source, target, now), now)
            if virement.status == VirementStatus.EXECUTED:
                source.give_to(target, virement.amount_minor, now)
        step = "approve" if is_first else "accept"
        caller.finish(
            decision,
            f"finance.virement.{step}",
            VIREMENT,
            virement.pk,
            own,
            {**_amounts(virement), "status": virement.status, "motion_id": str(virement.ratified_motion_id or "")},
        )
        return virement


def _require_next_person(caller: Caller, own: CommitteeWorkspace, virement: BudgetVirement) -> None:
    if virement.status == VirementStatus.PROPOSED:
        require_second_person(caller, own, virement.proposed_by_id)
        return
    earlier = [person for person in (virement.proposed_by_id, virement.approved_by_id) if person is not None]
    if caller.user.pk in earlier:
        raise PermissionDeniedError(
            "Someone who has not taken part yet must accept this.", details={"policy_id": "pol.no-self-decision"}
        )
    for person_id in earlier:
        require_still_trusted(caller.held[person_id])


def _lock_both(virement: BudgetVirement, now: datetime) -> tuple[BudgetLine, BudgetLine]:
    ids = (virement.source_line_id, virement.target_line_id)
    budget_of = dict(BudgetLine.objects.filter(pk__in=ids).values_list("pk", "budget_id"))
    budgets = lock_budgets(*set(budget_of.values()))
    lines = lock_lines(*ids)
    for line in lines.values():
        line.budget = budgets[line.budget_id]
        line.budget.require_spendable(now)
    return lines[ids[0]], lines[ids[1]]


def _agree(
    caller: Caller, virement: BudgetVirement, source: BudgetLine, target: BudgetLine, motion: CommitteeMotion | None
) -> None:
    # Other moves out of the line since this one was proposed can make it one that needs a motion.
    tier = _tier(source, source.budget, target.budget, virement.amount_minor)
    if tier is VirementTier.INTRA_MINOR and virement.tier == VirementTier.INTRA_MINOR:
        if motion is not None:
            raise ValidationError("A small move needs no motion. Leave it out, so the motion can be used elsewhere.")
    elif motion is None:
        raise ConflictError(NEEDS_A_MOTION, details={"tier": VirementTier.INTRA_MAJOR.value})
    elif virement.tier == VirementTier.INTRA_MINOR:
        virement.tier = tier.value
    if tier is VirementTier.CROSS_COMMITTEE:
        _working_link(virement, source, target, caller.now)
    virement.approve(caller.user, motion, caller.now)


def _working_link(
    virement: BudgetVirement, source: BudgetLine, target: BudgetLine, now: datetime
) -> CrossCommitteeCollaborationLink:
    """What the two committees share now: a joint channel, or one of the two budgets by name. Ending it holds the
    committee, which this holds too, so it cannot end before the money has moved."""
    sides = (virement.source_workspace_id, virement.target_workspace_id)
    link = (
        CrossCommitteeCollaborationLink.objects.filter(
            Q(source_committee=sides[0], target_committee=sides[1])
            | Q(source_committee=sides[1], target_committee=sides[0]),
            Q(link_type=LinkKind.JOINT_CHANNEL.value)
            | Q(
                resource_type=ResourceType.FINANCE_BUDGET.value,
                resource_id__in=[source.budget_id, target.budget_id],
            ),
            status=LinkStatus.ACTIVE.value,
            expires_at__gt=now,
        )
        .order_by("-expires_at", "pk")
        .first()
    )
    if link is None:
        raise ConflictError("These committees no longer share anything. Agree to share a budget before moving money.")
    return link
