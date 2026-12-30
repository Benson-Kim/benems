"""Who sits on a committee. A seat and the access that comes with it begin and end together."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import QuerySet

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision, authority_ends
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import load_actor
from apps.identity.services.directory import sees_directory
from apps.identity.services.grants import (
    GrantRequest,
    announce_ended,
    end_grant,
    open_grant,
    refuse_ending_after,
    require_usable,
)
from apps.identity.services.scopes import resolve_scope
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.workspaces.domain.offices import Office, may_vote, role_for
from apps.workspaces.domain.quorum import MotionStatus
from apps.workspaces.models import CommitteeMembership, CommitteeVote, CommitteeWorkspace
from apps.workspaces.services.access import (
    grant_not_ended,
    holds_live_grant,
    holds_office,
    own_seat,
    seats,
)
from apps.workspaces.services.locks import (
    MEMBERSHIP,
    Caller,
    committee_scope,
    hold_working,
    hold_workspaces,
    names_of,
    reading,
    writing,
)

# Names everyone may see, so that people without a staff role still know whom to ask.
PUBLIC_OFFICES = frozenset({Office.CHAIR.value, Office.SECRETARY.value})


@dataclass(frozen=True, slots=True)
class Appointment:
    user_id: uuid.UUID
    office: Office
    role: Role | None = None
    voting_member: bool | None = None
    seconded_by_id: uuid.UUID | None = None
    valid_until: datetime | None = None
    note: str = ""


@dataclass(frozen=True, slots=True)
class Seat:
    membership: CommitteeMembership
    # None for someone whose name the reader may not see.
    name: str | None


@dataclass(frozen=True, slots=True)
class Roster:
    workspace: CommitteeWorkspace
    seats: list[Seat]
    # People who can open the committee without sitting on it.
    others_with_access: int


def describe_seats(caller: Caller, rows: list[CommitteeMembership]) -> list[Seat]:
    names = names_of(caller, [row.user_id for row in rows])
    sees_all = sees_directory(caller.user, caller.now)
    return [
        Seat(
            row,
            names.get(row.user_id, "")
            if sees_all or row.user_id == caller.user.pk or row.office in PUBLIC_OFFICES
            else None,
        )
        for row in rows
    ]


def list_members(user: AppUser, workspace_id: uuid.UUID, *, now: datetime) -> Roster:
    with reading(user, now) as caller:
        workspace = caller.find_workspace(workspace_id)
        with caller.elevated():
            rows = list(
                seats(now).filter(workspace=workspace).select_related("role_grant").order_by("created_at", "id")
            )
            others = (
                RoleGrant.objects.filter(
                    holds_live_grant(now, prefix=""), scope_type=ScopeType.COMMITTEE.value, scope_id=workspace.pk
                )
                .exclude(pk__in=[row.role_grant_id for row in rows])
                .count()
            )
        caller.disclose(MEMBERSHIP, [row.pk for row in rows])
        return Roster(workspace, describe_seats(caller, rows), others)


def get_seat(user: AppUser, workspace_id: uuid.UUID, membership_id: uuid.UUID, *, now: datetime) -> Seat:
    """One seat, also after it ended."""
    with reading(user, now) as caller:
        workspace = caller.find_workspace(workspace_id)
        with caller.elevated():
            found = (
                CommitteeMembership.objects.filter(pk=membership_id, workspace=workspace)
                .select_related("role_grant")
                .first()
            )
        if found is None:
            raise NotFoundError("Seat not found.")
        caller.disclose(MEMBERSHIP, [found.pk])
        return describe_seats(caller, [found])[0]


def _authorize_change(
    caller: Caller, workspace: CommitteeWorkspace, office: Office, *, gives_access: bool
) -> PolicyDecision:
    """Access administrators decide every seat. The chair decides the others, on their own committee only, and never
    gives anyone safeguarding clearance."""
    decision = caller.authorize(Action.WORKSPACE_APPOINT, workspace)
    if decision.grant is not None and decision.grant.role != Role.COMMITTEE_MEMBER:
        return decision
    if not holds_office(own_seat(caller.user, workspace.pk, caller.reach, caller.now), Office.CHAIR):
        raise PermissionDeniedError(
            "Only an access administrator or the chair can change who sits on a committee.",
            details={"policy_id": f"{decision.policy_id}:chair"},
        )
    if office is Office.CHAIR:
        raise PermissionDeniedError(
            "Only an access administrator can choose the chair.", details={"policy_id": f"{decision.policy_id}:chair"}
        )
    if gives_access and workspace.is_safeguarding_compartment:
        raise PermissionDeniedError(
            "Only a custodian can seat someone on a safeguarding committee.",
            details={"policy_id": f"{decision.policy_id}:safeguarding"},
        )
    return decision


def _refuse_dropping_votes(membership: CommitteeMembership, decision: PolicyDecision) -> None:
    """A vote counts while its voter sits on the committee, and the chair must not choose which votes count."""
    if decision.grant is None or decision.grant.role != Role.COMMITTEE_MEMBER:
        return
    if CommitteeVote.objects.filter(
        workspace=membership.workspace_id, voter=membership.user_id, motion__status=MotionStatus.OPEN.value
    ).exists():
        raise ConflictError(
            "This person voted on a motion that is still open. Close it first, or ask an access administrator."
        )


def _end_of_term(caller: Caller, workspace: CommitteeWorkspace, asked: datetime | None) -> datetime | None:
    """The date asked for, but never past the end of a working group's mandate or of the appointer's own access."""
    if asked is not None and asked <= caller.now:
        raise ValidationError("valid_until must be in the future.")
    ends = min((end for end in (asked, workspace.mandate_valid_until) if end is not None), default=None)
    refuse_ending_after(
        authority_ends(
            load_actor(caller.user),
            Action.WORKSPACE_APPOINT,
            AuthorizationContext(now=caller.now, required_scope=committee_scope(workspace)),
        ),
        ends,
    )
    return ends


def _taken_seats(workspace: CommitteeWorkspace, now: datetime) -> QuerySet[CommitteeMembership]:
    """Closes seats whose access ended by itself, which would block the next appointment, and returns the others."""
    open_seats = CommitteeMembership.objects.filter(workspace=workspace, ended_at__isnull=True)
    taken = open_seats.filter(grant_not_ended(now))
    open_seats.exclude(pk__in=taken.values("pk")).update(ended_at=now)
    return taken


def _end_access_without_seat(
    caller: Caller, workspace: CommitteeWorkspace, holder: AppUser, role: Role
) -> RoleGrant | None:
    """Someone invited to the committee holds the role already, and it cannot be held twice. Safeguarding clearance
    that the seat would not give back is left alone, so the appointment is refused instead."""
    grants = RoleGrant.objects.select_for_update(of=("self",)).filter(
        grant_not_ended(caller.now, prefix=""),
        user=holder,
        role=role.value,
        scope_type=ScopeType.COMMITTEE.value,
        scope_id=workspace.pk,
        committee_membership__isnull=True,
    )
    if not workspace.is_safeguarding_compartment:
        grants = grants.filter(has_safeguarding_grant=False)
    held = grants.first()
    if held is not None:
        end_grant(held, "Replaced by a seat on the committee.", holder=holder, by=caller.user, now=caller.now)
        announce_ended(held)
    return held


def appoint(actor: AppUser, workspace_id: uuid.UUID, wanted: Appointment, *, now: datetime) -> Seat:
    if wanted.user_id == actor.pk:
        raise PermissionDeniedError("You cannot appoint yourself.", details={"policy_id": "pol.no-self-grant"})
    role = role_for(wanted.office, wanted.role.value if wanted.role else None)
    if role is None:
        raise ValidationError("That role does not fit this office.")
    votes = may_vote(wanted.office) if wanted.voting_member is None else wanted.voting_member
    if votes and not may_vote(wanted.office):
        raise ValidationError("An observer does not vote.")
    with writing(actor, now, people=[wanted.user_id], changes_access=True) as caller:
        caller.find_workspace(workspace_id)
        with caller.elevated():
            resolved = resolve_scope(ScopeType.COMMITTEE, workspace_id, "", hold=True)
            workspace = hold_working(caller, workspace_id)
            decision = _authorize_change(caller, workspace, wanted.office, gives_access=True)
            target = require_usable(caller.held, wanted.user_id)
            ends = _end_of_term(caller, workspace, wanted.valid_until)
            assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "committee seats")
            current = _taken_seats(workspace, now)
            if current.filter(user=target).exists():
                raise ConflictError("This person already sits on this committee. End that seat first.")
            if wanted.office is Office.CHAIR and current.filter(office=Office.CHAIR.value).exists():
                raise ConflictError("This committee already has a chair. End that seat first.")
            if wanted.seconded_by_id is not None:
                if wanted.seconded_by_id in (actor.pk, target.pk):
                    raise ValidationError("Someone else on the committee must second an appointment.")
                if not current.filter(user_id=wanted.seconded_by_id).exists():
                    raise ValidationError("Only someone on the committee can second an appointment.")
            replaced = _end_access_without_seat(caller, workspace, target, Role(role))
            grant = open_grant(
                GrantRequest(
                    user_id=target.pk,
                    role=Role(role),
                    scope_type=ScopeType.COMMITTEE,
                    scope_id=workspace.pk,
                    reason=wanted.note.strip() or f"Appointed as {wanted.office.value}.",
                    sensitivity_tier=SensitivityTier(workspace.default_sensitivity_tier),
                    has_safeguarding_grant=workspace.is_safeguarding_compartment,
                    valid_until=ends,
                ),
                resolved,
                target=target,
                approver=caller.user,
                now=now,
            )
            try:
                with transaction.atomic():
                    membership = CommitteeMembership.objects.create(
                        role_grant=grant,
                        user=target,
                        workspace=workspace,
                        office=wanted.office.value,
                        voting_member=votes,
                        appointed_by=caller.user,
                        seconded_by_id=wanted.seconded_by_id,
                        appointment_note=wanted.note.strip(),
                        created_at=now,
                    )
            except IntegrityError:
                raise ConflictError("This seat was filled meanwhile. Load the committee again.") from None
            target.bump_authorization_revision()
            enqueue_outbox_event("identity.grant_assigned", {"grant_id": str(grant.pk), "user_id": str(target.pk)})
        caller.finish(
            decision,
            "workspace.member.appoint",
            MEMBERSHIP,
            membership.pk,
            workspace,
            {"user_id": str(target.pk), "office": membership.office, "grant_id": str(grant.pk)}
            | ({"replaced_grant_id": str(replaced.pk)} if replaced else {}),
        )
        return describe_seats(caller, [membership])[0]


def remove(actor: AppUser, workspace_id: uuid.UUID, membership_id: uuid.UUID, note: str, *, now: datetime) -> Seat:
    if not note.strip():
        raise ValidationError("Say why this seat ends.")
    with reading(actor, now) as caller:
        caller.find_workspace(workspace_id)
        with caller.elevated():
            holder_id = (
                CommitteeMembership.objects.filter(pk=membership_id, workspace_id=workspace_id)
                .values_list("user_id", flat=True)
                .first()
            )
    if holder_id is None:
        raise NotFoundError("Seat not found.")
    with writing(actor, now, people=[holder_id], changes_access=True) as caller:
        caller.find_workspace(workspace_id)
        with caller.elevated():
            workspace = hold_workspaces(caller, workspace_id)[workspace_id]
            assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "committee seats")
            membership = (
                CommitteeMembership.objects.select_for_update(of=("self", "role_grant"))
                .select_related("role_grant")
                .get(pk=membership_id)
            )
            decision = _authorize_change(caller, workspace, Office(membership.office), gives_access=False)
            if membership.ended_at is not None:
                raise ConflictError("This seat has already ended.")
            _refuse_dropping_votes(membership, decision)
            grant = membership.role_grant
            membership.removal_note = note.strip()
            membership.ended_at = now
            membership.save(update_fields=["removal_note", "ended_at"])
            if grant.revoked_at is None:
                end_grant(grant, note, holder=caller.held[holder_id], by=caller.user, now=now)
                announce_ended(grant)
        caller.finish(
            decision,
            "workspace.member.remove",
            MEMBERSHIP,
            membership.pk,
            workspace,
            {"user_id": str(holder_id), "office": membership.office, "grant_id": str(grant.pk)},
        )
        return describe_seats(caller, [membership])[0]
