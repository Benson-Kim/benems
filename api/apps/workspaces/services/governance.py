"""Motions, the votes on them and the people who stand aside. Open to a committee's own people and to nobody above
them; another committee or a guest sees a motion only once it is shown to them, and never who voted how."""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from django.db import DatabaseError, IntegrityError, transaction

from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.platform.db.guards import refused_by_guard
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.records import VersionGuard
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.paging import Keyset, cursor_page
from apps.workspaces.domain.offices import SHARING_OFFICES
from apps.workspaces.domain.quorum import MotionCategory, MotionStatus, Tally, Threshold, VoteChoice
from apps.workspaces.domain.sharing import ResourceType
from apps.workspaces.models import (
    CommitteeConflictRecusal,
    CommitteeMotion,
    CommitteeVote,
    CommitteeWorkspace,
)
from apps.workspaces.services.access import holds_office, seats
from apps.workspaces.services.locks import (
    MOTION,
    RECUSAL,
    Caller,
    hold_working,
    lock_record,
    names_of,
    reading,
    writing,
)

NEWEST = Keyset("workspaces.motions", ("-created_at", "-id"))
MOTION_LABEL = "Motion"
_OUTCOME = ("status", "finalized_by", "finalized_at", "votes_for", "votes_against", "votes_abstained")


@dataclass(frozen=True, slots=True)
class MotionView:
    motion: CommitteeMotion
    # Votes that count so far, or that decided the motion.
    tally: Tally
    names: Mapping[uuid.UUID, str] = field(default_factory=dict)
    own_choice: VoteChoice | None = None
    recused_ids: frozenset[uuid.UUID] = frozenset()
    # The reader is not one of the committee's own people.
    is_shared: bool = False


@dataclass(frozen=True, slots=True)
class MotionPage:
    items: list[MotionView]
    next_cursor: str | None


def count_votes(motion: CommitteeMotion, now: datetime) -> Tally:
    """Votes of people who still sit on the committee, may vote and have not stood aside. Needs system rights."""
    recused = CommitteeConflictRecusal.objects.filter(motion=motion).values("user_id")
    counted = Counter(
        CommitteeVote.objects.filter(
            motion=motion,
            # By person: someone who changes office keeps the vote they cast from the earlier seat
            voter__in=seats(now).filter(workspace=motion.workspace_id, voting_member=True).values("user_id"),
        )
        .exclude(voter__in=recused)
        .values_list("choice", flat=True)
    )
    return Tally(counted[VoteChoice.FOR.value], counted[VoteChoice.AGAINST.value], counted[VoteChoice.ABSTAIN.value])


def _final_tally(motion: CommitteeMotion) -> Tally:
    return Tally(motion.votes_for or 0, motion.votes_against or 0, motion.votes_abstained or 0)


def describe_motion(caller: Caller, motion: CommitteeMotion) -> MotionView:
    """``motion`` as the reader may see it. Someone it is only shown to learns the outcome and no names."""
    if motion.workspace_id not in caller.reach.committee_ids:
        return MotionView(motion, _final_tally(motion), is_shared=True)
    with caller.elevated():
        tally = count_votes(motion, caller.now) if motion.status == MotionStatus.OPEN else _final_tally(motion)
        own = CommitteeVote.objects.filter(motion=motion, voter=caller.user).values_list("choice", flat=True).first()
        recused = frozenset(CommitteeConflictRecusal.objects.filter(motion=motion).values_list("user_id", flat=True))
    names = names_of(caller, [motion.moved_by_id, motion.finalized_by_id])
    return MotionView(motion, tally, names, VoteChoice(own) if own else None, recused)


def list_motions(
    user: AppUser, workspace_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> MotionPage:
    with reading(user, now) as caller:
        workspace = caller.own_workspace(workspace_id)
        page = cursor_page(CommitteeMotion.objects.filter(workspace=workspace), NEWEST, cursor=cursor, limit=limit)
        caller.disclose(MOTION, [row.pk for row in page.items])
        return MotionPage([describe_motion(caller, row) for row in page.items], page.next_cursor)


def get_motion(user: AppUser, motion_id: uuid.UUID, *, now: datetime) -> MotionView:
    with reading(user, now) as caller:
        opened = caller.reach.records(ResourceType.COMMITTEE_MOTION, now)
        motion = CommitteeMotion.objects.filter(opened, pk=motion_id).first()
        if motion is None:
            raise NotFoundError("Motion not found.")
        caller.disclose(MOTION, [motion.pk])
        return describe_motion(caller, motion)


def _require_open(motion: CommitteeMotion) -> None:
    if motion.status != MotionStatus.OPEN:
        raise ConflictError("This vote is closed.")


def _has_stood_aside(motion: CommitteeMotion, user: AppUser) -> bool:
    return CommitteeConflictRecusal.objects.filter(motion=motion, user=user).exists()


def _refuse_if_aside(motion: CommitteeMotion, caller: Caller, decision: PolicyDecision) -> None:
    if _has_stood_aside(motion, caller.user):
        raise PermissionDeniedError(
            "You stood aside from this motion, so someone else must do this.",
            details={"policy_id": f"{decision.policy_id}:recused"},
        )


def _hold_motion(workspace: CommitteeWorkspace, motion_id: uuid.UUID) -> CommitteeMotion:
    return lock_record(CommitteeMotion.objects.filter(workspace=workspace), motion_id, MOTION_LABEL)


def move_motion(
    user: AppUser,
    workspace_id: uuid.UUID,
    *,
    title: str,
    body: str,
    category: MotionCategory,
    threshold: Threshold,
    now: datetime,
) -> MotionView:
    with writing(user, now) as caller:
        caller.own_workspace(workspace_id)
        workspace = hold_working(caller, workspace_id)
        decision = caller.authorize(Action.WORKSPACE_TAKE_PART, workspace)
        seat = caller.seat(workspace)
        if not seat.voting_member:
            raise PermissionDeniedError(
                "Only voting members can put forward a motion.", details={"policy_id": f"{decision.policy_id}:voting"}
            )
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, MOTION_LABEL)
        with caller.elevated():
            motion = CommitteeMotion.objects.create(
                workspace=workspace,
                title=title.strip(),
                body=body.strip(),
                category=category.value,
                threshold=threshold.value,
                moved_by=caller.user,
                created_at=now,
                updated_at=now,
            )
        caller.finish(decision, "workspace.motion.create", MOTION, motion.pk, workspace, {"category": motion.category})
        return describe_motion(caller, motion)


def cast_vote(
    user: AppUser, workspace_id: uuid.UUID, motion_id: uuid.UUID, choice: VoteChoice, *, now: datetime
) -> MotionView:
    with writing(user, now) as caller:
        caller.own_workspace(workspace_id)
        workspace = hold_working(caller, workspace_id)
        decision = caller.authorize(Action.WORKSPACE_TAKE_PART, workspace)
        seat = caller.seat(workspace)
        if not seat.voting_member:
            raise PermissionDeniedError(
                "Your seat on this committee has no vote.", details={"policy_id": f"{decision.policy_id}:voting"}
            )
        with caller.elevated():
            motion = _hold_motion(workspace, motion_id)
            _require_open(motion)
            if _has_stood_aside(motion, caller.user):
                raise PermissionDeniedError(
                    "You stood aside from this motion, so you cannot vote on it.",
                    details={"policy_id": f"{decision.policy_id}:recused"},
                )
            try:
                with transaction.atomic():
                    CommitteeVote.objects.create(
                        motion=motion,
                        workspace=workspace,
                        membership=seat,
                        voter=caller.user,
                        choice=choice.value,
                        created_at=now,
                    )
            except IntegrityError:
                raise ConflictError("You have already voted on this motion. A vote cannot be changed.") from None
        # How someone voted belongs to the committee's record and not to the audit trail, which others read.
        caller.finish(decision, "workspace.motion.vote", MOTION, motion.pk, workspace)
        return describe_motion(caller, motion)


def stand_aside(
    user: AppUser,
    workspace_id: uuid.UUID,
    motion_id: uuid.UUID,
    *,
    member_id: uuid.UUID | None,
    reason: str,
    now: datetime,
) -> CommitteeConflictRecusal:
    """Someone declares a conflict for themselves, or the chair or secretary does it for them before they vote."""
    if not reason.strip():
        raise ValidationError("Say what the conflict is.")
    with writing(user, now) as caller:
        caller.own_workspace(workspace_id)
        workspace = hold_working(caller, workspace_id)
        decision = caller.authorize(Action.WORKSPACE_TAKE_PART, workspace)
        seat = caller.seat(workspace)
        person_id = member_id or caller.user.pk
        if person_id != caller.user.pk and not holds_office(seat, *SHARING_OFFICES):
            raise PermissionDeniedError(
                "Only the chair or secretary can record a conflict for someone else.",
                details={"policy_id": f"{decision.policy_id}:chair"},
            )
        with caller.elevated():
            if not seats(now).filter(workspace=workspace, user_id=person_id).exists():
                raise NotFoundError("This person does not sit on the committee.")
            motion = _hold_motion(workspace, motion_id)
            _require_open(motion)
            if person_id != caller.user.pk:
                _refuse_if_aside(motion, caller, decision)
                # Whoever leads the vote sees how it stands, so they must not choose which votes count.
                if CommitteeVote.objects.filter(motion=motion, voter=person_id).exists():
                    raise PermissionDeniedError(
                        "This person has already voted, so only they can stand aside.",
                        details={"policy_id": f"{decision.policy_id}:voted"},
                    )
            try:
                with transaction.atomic():
                    recusal = CommitteeConflictRecusal.objects.create(
                        workspace=workspace,
                        motion=motion,
                        user_id=person_id,
                        declared_by=caller.user,
                        reason=reason.strip(),
                        created_at=now,
                    )
            except IntegrityError:
                raise ConflictError("This person already stands aside from this motion.") from None
        caller.finish(
            decision,
            "workspace.motion.recuse",
            RECUSAL,
            recusal.pk,
            workspace,
            {"motion_id": str(motion.pk), "user_id": str(person_id)},
        )
        return recusal


def get_recusal(
    user: AppUser, workspace_id: uuid.UUID, recusal_id: uuid.UUID, *, now: datetime
) -> CommitteeConflictRecusal:
    with reading(user, now) as caller:
        workspace = caller.own_workspace(workspace_id)
        found = CommitteeConflictRecusal.objects.filter(workspace=workspace, pk=recusal_id).first()
        if found is None:
            raise NotFoundError("Recusal not found.")
        caller.disclose(RECUSAL, [found.pk])
        return found


def _record_outcome(motion: CommitteeMotion, tally: Tally, caller: Caller) -> None:
    motion.finalized_by, motion.finalized_at = caller.user, caller.now
    motion.votes_for, motion.votes_against = tally.in_favour, tally.against
    motion.votes_abstained = tally.abstained


def close_motion(
    user: AppUser,
    workspace_id: uuid.UUID,
    motion_id: uuid.UUID,
    *,
    withdraw: bool,
    expected: VersionGuard,
    now: datetime,
) -> MotionView:
    """End the vote. The votes decide the outcome; the person who closes it only says that voting is over."""
    with writing(user, now) as caller:
        caller.own_workspace(workspace_id)
        workspace = hold_working(caller, workspace_id)
        decision = caller.authorize(Action.WORKSPACE_TAKE_PART, workspace)
        seat = caller.seat(workspace)
        with caller.elevated():
            motion = _hold_motion(workspace, motion_id)
            expected.check(motion.version)
            _require_open(motion)
            leads = holds_office(seat, *SHARING_OFFICES)
            if not leads and not (withdraw and motion.moved_by_id == caller.user.pk):
                raise PermissionDeniedError(
                    "Only the chair or secretary can close a vote.",
                    details={"policy_id": f"{decision.policy_id}:chair"},
                )
            _refuse_if_aside(motion, caller, decision)
            tally = count_votes(motion, now)
            if withdraw:
                motion.status = MotionStatus.WITHDRAWN
            else:
                _require_decidable(workspace, motion, tally, caller)
                motion.status = (
                    MotionStatus.ADOPTED if tally.carries(Threshold(motion.threshold)) else MotionStatus.REJECTED
                )
            _record_outcome(motion, tally, caller)
            try:
                with transaction.atomic():
                    motion.save_revision(_OUTCOME, now)
            except DatabaseError as error:
                # Access can end without the committee being held, so the database may count one vote fewer
                if not refused_by_guard(error):
                    raise
                raise ConflictError("Who may vote changed just now. Load the motion again.") from None
        caller.finish(
            decision, "workspace.motion.finalize", MOTION, motion.pk, workspace, {"status": str(motion.status)}
        )
        return describe_motion(caller, motion)


def withdraw_open_motions(caller: Caller, workspace: CommitteeWorkspace) -> list[uuid.UUID]:
    """End the votes of a committee that closes, because nobody can end them afterwards. ``workspace`` is held.

    Whoever closes a committee may not see its votes, so they are not told that there were any."""
    open_motions = CommitteeMotion.objects.filter(workspace=workspace, status=MotionStatus.OPEN.value)
    with caller.elevated():
        ids = list(open_motions.order_by("pk").values_list("pk", flat=True))
        if not ids:
            return []
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, MOTION_LABEL, names=ids)
        for motion in open_motions.select_for_update().order_by("pk"):
            if _has_stood_aside(motion, caller.user):
                raise PermissionDeniedError(
                    "You stood aside from a vote that is still open here, so someone else must close this committee.",
                    details={"policy_id": "pol.workspace.create.v1:recused"},
                )
            motion.status = MotionStatus.WITHDRAWN
            _record_outcome(motion, count_votes(motion, caller.now), caller)
            motion.save_revision(_OUTCOME, caller.now)
    return ids


def _require_decidable(workspace: CommitteeWorkspace, motion: CommitteeMotion, tally: Tally, caller: Caller) -> None:
    if not tally.has_quorum(workspace.quorum_count):
        raise ConflictError(
            f"{workspace.quorum_count} members must vote before this can be decided. {tally.cast} have.",
            details={"quorum": workspace.quorum_count, "votes": tally.cast},
        )
    needs_second = motion.category == MotionCategory.FINANCE and workspace.requires_dual_control_finance
    if needs_second and motion.moved_by_id == caller.user.pk:
        raise PermissionDeniedError(
            "Someone other than the person who put it forward must close a vote about money.",
            details={"policy_id": "pol.workspace.dual-control"},
        )
