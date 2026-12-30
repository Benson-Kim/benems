"""What a committee shows to others: one record to one other committee, or one record to a guest.

Three people agree before another committee sees anything: a member proposes, the chair or secretary approves, and the
other committee's chair or secretary accepts. Either committee can end it alone, at once.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet

from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services import custody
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
from apps.platform.records import VersionGuard
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import Keyset, cursor_page
from apps.workspaces.domain.offices import SHARING_OFFICES, Office
from apps.workspaces.domain.sharing import (
    MAX_GUEST_DAYS,
    MAX_LINK_DAYS,
    AccessMode,
    LinkKind,
    LinkStatus,
    ResourceType,
)
from apps.workspaces.models import (
    CommitteeMembership,
    CommitteeMotion,
    CommitteeWorkspace,
    CrossCommitteeCollaborationLink,
    SchoolActivityWindow,
    WorkspaceResourcePin,
)
from apps.workspaces.services.access import grant_not_ended, holds_live_grant, holds_office, open_pins
from apps.workspaces.services.governance import MotionView, describe_motion
from apps.workspaces.services.locks import (
    LINK,
    PIN,
    Caller,
    committee_scope,
    hold_working,
    hold_workspaces,
    lock_record,
    names_of,
    reading,
    require_working,
    writing,
)

NEWEST = Keyset("workspaces.links", ("-created_at", "-id"))
LINK_LABEL = "Shared record"
# The same words whether there is no such committee or one that must not be named.
CANNOT_SHARE = "Your committee cannot share with a committee of this code."
NOT_THEIRS = "This record does not belong to your committee."
NO_PIN = "Guest access not found."


@dataclass(frozen=True, slots=True)
class LinkProposal:
    source_committee_id: uuid.UUID
    target_code: str
    link_type: LinkKind
    purpose: str
    days: int
    resource_type: ResourceType | None = None
    resource_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class LinkView:
    link: CrossCommitteeCollaborationLink
    status: str
    source_name: str
    target_name: str
    # The record itself, for as long as the reader may open it.
    motion: MotionView | None = None
    window: SchoolActivityWindow | None = None


@dataclass(frozen=True, slots=True)
class LinkPage:
    items: list[LinkView]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class GuestPin:
    pin: WorkspaceResourcePin
    guest_id: uuid.UUID
    name: str
    until: datetime | None


@dataclass(frozen=True, slots=True)
class PinnedRecord:
    pin: WorkspaceResourcePin
    workspace_name: str
    until: datetime | None
    motion: MotionView | None = None
    window: SchoolActivityWindow | None = None


def _owns(workspace_id: uuid.UUID, kind: ResourceType, resource_id: uuid.UUID) -> bool:
    model = CommitteeMotion if kind is ResourceType.COMMITTEE_MOTION else SchoolActivityWindow
    return model._default_manager.filter(pk=resource_id, workspace_id=workspace_id).exists()


def _record(
    caller: Caller, kind: str, resource_id: uuid.UUID | None
) -> tuple[MotionView | None, SchoolActivityWindow | None]:
    if resource_id is None:
        return None, None
    opened = caller.reach.records(ResourceType(kind), caller.now)
    if kind == ResourceType.COMMITTEE_MOTION:
        motion = CommitteeMotion.objects.filter(opened, pk=resource_id).first()
        return (describe_motion(caller, motion) if motion else None), None
    return None, SchoolActivityWindow.objects.filter(opened, pk=resource_id).first()


def _status(link: CrossCommitteeCollaborationLink, now: datetime, *, source_is_closed: bool = False) -> str:
    """What a closed committee shared is no longer open to anyone else. A closed committee may still read what was
    shared with it, so that side ends nothing."""
    has_ended = source_is_closed or link.expires_at <= now
    return "expired" if link.status != LinkStatus.REVOKED and has_ended else link.status


def _visible_links(caller: Caller) -> Q:
    own = caller.reach.committee_ids
    # Until the committee that owns the record has approved it, a proposal is its own affair.
    return Q(source_committee__in=own) | Q(target_committee__in=own, approved_by_source__isnull=False)


def _describe(caller: Caller, link: CrossCommitteeCollaborationLink) -> LinkView:
    with caller.elevated():
        sides = CommitteeWorkspace.objects.in_bulk([link.source_committee_id, link.target_committee_id])
    source = sides[link.source_committee_id]
    motion, window = _record(caller, link.resource_type, link.resource_id)
    return LinkView(
        link,
        _status(link, caller.now, source_is_closed=source.archived_at is not None),
        source.name,
        sides[link.target_committee_id].name,
        motion,
        window,
    )


def list_links(user: AppUser, *, cursor: str | None, limit: int, now: datetime) -> LinkPage:
    with reading(user, now) as caller:
        rows = CrossCommitteeCollaborationLink.objects.filter(_visible_links(caller))
        page = cursor_page(rows, NEWEST, cursor=cursor, limit=limit)
        caller.disclose(LINK, [row.pk for row in page.items])
        return LinkPage([_describe(caller, row) for row in page.items], page.next_cursor)


def get_link(user: AppUser, link_id: uuid.UUID, *, now: datetime) -> LinkView:
    with reading(user, now) as caller:
        link = _find_link(caller, link_id)
        caller.disclose(LINK, [link.pk])
        return _describe(caller, link)


def _find_link(caller: Caller, link_id: uuid.UUID) -> CrossCommitteeCollaborationLink:
    link = CrossCommitteeCollaborationLink.objects.filter(_visible_links(caller), pk=link_id).first()
    if link is None:
        raise NotFoundError(f"{LINK_LABEL} not found.")
    return link


def _require_lead(caller: Caller, workspace: CommitteeWorkspace, decision: PolicyDecision) -> None:
    if not holds_office(caller.seat(workspace), *SHARING_OFFICES):
        raise PermissionDeniedError(
            "Only the chair or secretary can decide what their committee shares.",
            details={"policy_id": f"{decision.policy_id}:chair"},
        )


def propose_link(user: AppUser, proposal: LinkProposal, *, now: datetime) -> LinkView:
    if not 1 <= proposal.days <= MAX_LINK_DAYS:
        raise ValidationError(f"Sharing lasts between 1 and {MAX_LINK_DAYS} days.")
    if not proposal.purpose.strip():
        raise ValidationError("Say what the other committee needs this for.")
    names_record = proposal.resource_type is not None and proposal.resource_id is not None
    if names_record != (proposal.link_type is LinkKind.RESOURCE):
        raise ValidationError("Name the one record to share, or agree a joint channel without one.")
    with writing(user, now) as caller:
        source = caller.own_workspace(proposal.source_committee_id)
        with caller.elevated():
            target_id = (
                CommitteeWorkspace.objects.filter(
                    code=proposal.target_code.strip().upper(),
                    is_safeguarding_compartment=source.is_safeguarding_compartment,
                    archived_at__isnull=True,
                )
                .exclude(pk=source.pk)
                .values_list("pk", flat=True)
                .first()
            )
        if target_id is None:
            raise ValidationError(CANNOT_SHARE)
        source = hold_workspaces(caller, source.pk, target_id)[source.pk]
        require_working(source, now)
        decision = caller.authorize(Action.COLLABORATION_MANAGE, source)
        caller.seat(source)
        with caller.elevated():
            if (
                proposal.resource_type is not None
                and proposal.resource_id is not None
                and not _owns(source.pk, proposal.resource_type, proposal.resource_id)
            ):
                raise ValidationError(NOT_THEIRS)
            assert_lock_rank(LockRank.DOMAIN_AGGREGATE, LINK_LABEL)
            link = CrossCommitteeCollaborationLink.objects.create(
                link_type=proposal.link_type.value,
                source_committee=source,
                target_committee_id=target_id,
                resource_type=proposal.resource_type.value if proposal.resource_type else "",
                resource_id=proposal.resource_id,
                purpose=proposal.purpose.strip(),
                proposed_by=caller.user,
                created_at=now,
                updated_at=now,
                expires_at=now + timedelta(days=proposal.days),
            )
        caller.finish(
            decision, "workspace.link.propose", LINK, link.pk, source, {"target_committee_id": str(target_id)}
        )
        return _describe(caller, link)


def _people_of(user: AppUser, link_id: uuid.UUID, now: datetime) -> list[uuid.UUID]:
    with reading(user, now) as caller:
        link = _find_link(caller, link_id)
        return [person for person in (link.proposed_by_id, link.approved_by_source_id) if person is not None]


def _require_next(link: CrossCommitteeCollaborationLink, status: LinkStatus, now: datetime) -> None:
    current = _status(link, now)
    if current != status:
        raise ConflictError(f"This proposal is {current.replace('_', ' ')}.")


def approve_source(user: AppUser, link_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> LinkView:
    with writing(user, now, people=_people_of(user, link_id, now)) as caller:
        source_id = _find_link(caller, link_id).source_committee_id
        source = hold_working(caller, caller.own_workspace(source_id).pk)
        decision = caller.authorize(Action.COLLABORATION_MANAGE, source)
        _require_lead(caller, source, decision)
        with caller.elevated():
            link = lock_record(CrossCommitteeCollaborationLink.objects.all(), link_id, LINK_LABEL)
            expected.check(link.version)
            _require_next(link, LinkStatus.PROPOSED, now)
            proposer = caller.held[link.proposed_by_id]
            custody.require_still_trusted(proposer)
            custody.refuse_own_appointee(
                caller.user, proposer, Action.COLLABORATION_MANAGE, now=now, scope=committee_scope(source)
            )
            link.status = LinkStatus.SOURCE_APPROVED
            link.approved_by_source = caller.user
            link.save_revision(("status", "approved_by_source"), now)
        caller.finish(decision, "workspace.link.approve", LINK, link.pk, source)
        return _describe(caller, link)


def accept_target(user: AppUser, link_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> LinkView:
    people = _people_of(user, link_id, now)
    if user.pk in people:
        raise PermissionDeniedError(
            "Someone who has not taken part yet must accept this.", details={"policy_id": "pol.no-self-decision"}
        )
    with writing(user, now, people=people) as caller:
        found = _find_link(caller, link_id)
        caller.own_workspace(found.target_committee_id)
        held = hold_workspaces(caller, found.source_committee_id, found.target_committee_id)
        source, target = held[found.source_committee_id], held[found.target_committee_id]
        require_working(source, now)
        require_working(target, now)
        decision = caller.authorize(Action.COLLABORATION_MANAGE, target)
        _require_lead(caller, target, decision)
        with caller.elevated():
            link = lock_record(CrossCommitteeCollaborationLink.objects.all(), link_id, LINK_LABEL)
            expected.check(link.version)
            _require_next(link, LinkStatus.SOURCE_APPROVED, now)
            for person_id in (link.proposed_by_id, link.approved_by_source_id):
                if person_id is not None:
                    custody.require_still_trusted(caller.held[person_id])
            link.status = LinkStatus.ACTIVE
            link.accepted_by_target = caller.user
            link.save_revision(("status", "accepted_by_target"), now)
        caller.finish(decision, "workspace.link.accept", LINK, link.pk, target)
        return _describe(caller, link)


def revoke_link(user: AppUser, link_id: uuid.UUID, reason: str, *, now: datetime) -> LinkView:
    """Takes no version, because ending it is right whatever anyone else just did to it."""
    with writing(user, now) as caller:
        found = _find_link(caller, link_id)
        sides = [found.source_committee_id, found.target_committee_id]
        own_id = next(side for side in sides if side in caller.reach.committee_ids)
        own = hold_workspaces(caller, own_id)[own_id]
        decision = caller.authorize(Action.COLLABORATION_MANAGE, own)
        _require_lead(caller, own, decision)
        with caller.elevated():
            link = lock_record(CrossCommitteeCollaborationLink.objects.all(), link_id, LINK_LABEL)
            if link.status == LinkStatus.REVOKED:
                raise ConflictError("This has already ended.")
            link.status = LinkStatus.REVOKED
            link.revoked_by, link.revoked_at = caller.user, now
            link.revocation_reason = reason.strip()
            link.save_revision(("status", "revoked_by", "revoked_at", "revocation_reason"), now)
        caller.finish(decision, "workspace.link.revoke", LINK, link.pk, own)
        return _describe(caller, link)


def _require_chair(caller: Caller, workspace: CommitteeWorkspace, decision: PolicyDecision) -> CommitteeMembership:
    """Not even an administrator, who cannot open the committee's records, may show one to someone."""
    seat = caller.seat(workspace)
    if not holds_office(seat, Office.CHAIR):
        raise PermissionDeniedError(
            "Only the chair can let a guest see a record.", details={"policy_id": f"{decision.policy_id}:chair"}
        )
    return seat


def _guest_grants(workspace_id: uuid.UUID, now: datetime) -> Q:
    return holds_live_grant(now, prefix="") & Q(
        role=Role.EXTERNAL_GUEST.value, scope_type=ScopeType.COMMITTEE.value, scope_id=workspace_id
    )


def _guest_pins(caller: Caller, rows: list[WorkspaceResourcePin]) -> list[GuestPin]:
    names = names_of(caller, [pin.grant.user_id for pin in rows])
    return [GuestPin(pin, pin.grant.user_id, names.get(pin.grant.user_id, ""), pin.expires_at) for pin in rows]


def _pins_of(workspace: CommitteeWorkspace) -> QuerySet[WorkspaceResourcePin]:
    return WorkspaceResourcePin.objects.filter(workspace=workspace).select_related("grant")


def list_pins(user: AppUser, workspace_id: uuid.UUID, *, now: datetime) -> list[GuestPin]:
    """What is open to guests of a committee now, for its own people."""
    with reading(user, now) as caller:
        workspace = caller.own_workspace(workspace_id)
        with caller.elevated():
            rows = list(
                _pins_of(workspace)
                .filter(holds_live_grant(now, prefix="grant__"), revoked_at__isnull=True, expires_at__gt=now)
                .order_by("created_at", "id")
            )
        caller.disclose(PIN, [pin.pk for pin in rows])
        return _guest_pins(caller, rows)


def get_pin(user: AppUser, workspace_id: uuid.UUID, pin_id: uuid.UUID, *, now: datetime) -> GuestPin:
    with reading(user, now) as caller:
        workspace = caller.own_workspace(workspace_id)
        with caller.elevated():
            found = _pins_of(workspace).filter(pk=pin_id).first()
        if found is None:
            raise NotFoundError(NO_PIN)
        caller.disclose(PIN, [found.pk])
        return _guest_pins(caller, [found])[0]


def _close_lapsed_pins(grant: RoleGrant, now: datetime) -> None:
    """One that ran out would otherwise keep the same record from being opened again."""
    WorkspaceResourcePin.objects.filter(grant=grant, revoked_at__isnull=True, expires_at__lte=now).update(
        revoked_at=now
    )


def pin_for_guest(
    user: AppUser,
    workspace_id: uuid.UUID,
    *,
    guest_id: uuid.UUID,
    resource_type: ResourceType,
    resource_id: uuid.UUID,
    access_mode: AccessMode,
    days: int,
    now: datetime,
) -> GuestPin:
    if guest_id == user.pk:
        raise PermissionDeniedError("You cannot invite yourself.", details={"policy_id": "pol.no-self-grant"})
    if not 1 <= days <= MAX_GUEST_DAYS:
        raise ValidationError(f"A guest is invited for between 1 and {MAX_GUEST_DAYS} days.")
    if access_mode is AccessMode.WRITE and resource_type is not ResourceType.SCHOOL_ACTIVITY_WINDOW:
        raise ValidationError("A guest can only change a school visit window.")
    with writing(user, now, people=[guest_id], changes_access=True) as caller:
        caller.own_workspace(workspace_id)
        with caller.elevated():
            resolved = resolve_scope(ScopeType.COMMITTEE, workspace_id, "", hold=True)
        workspace = hold_working(caller, workspace_id)
        decision = caller.authorize(Action.WORKSPACE_APPOINT, workspace)
        own_access_ends = _require_chair(caller, workspace, decision).role_grant.valid_until
        if workspace.is_safeguarding_compartment:
            raise ConflictError("A safeguarding committee has no guests.")
        with caller.elevated():
            guest = require_usable(caller.held, guest_id)
            if not _owns(workspace.pk, resource_type, resource_id):
                raise ValidationError(NOT_THEIRS)
            assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "guest access")
            seats = CommitteeMembership.objects.filter(workspace=workspace, user=guest, ended_at__isnull=True)
            if seats.filter(grant_not_ended(now)).exists():
                raise ConflictError("This person sits on the committee and sees its records already.")
            grant = (
                RoleGrant.objects.select_for_update(of=("self",))
                .filter(_guest_grants(workspace.pk, now), user=guest)
                .first()
            )
            ends = now + timedelta(days=days)
            refuse_ending_after(own_access_ends, ends)
            if grant is None:
                grant = open_grant(
                    GrantRequest(
                        user_id=guest.pk,
                        role=Role.EXTERNAL_GUEST,
                        scope_type=ScopeType.COMMITTEE,
                        scope_id=workspace.pk,
                        reason="Invited to see a record.",
                        valid_until=ends,
                    ),
                    resolved,
                    target=guest,
                    approver=caller.user,
                    now=now,
                )
                enqueue_outbox_event("identity.grant_assigned", {"grant_id": str(grant.pk), "user_id": str(guest.pk)})
            _close_lapsed_pins(grant, now)
            try:
                with transaction.atomic():
                    pin = WorkspaceResourcePin.objects.create(
                        grant=grant,
                        workspace=workspace,
                        resource_type=resource_type.value,
                        resource_id=resource_id,
                        access_mode=access_mode.value,
                        pinned_by=caller.user,
                        created_at=now,
                        # A guest's access is never extended, so a record cannot stay open past its end
                        expires_at=min(ends, grant.valid_until or ends),
                    )
            except IntegrityError:
                raise ConflictError("This guest can already see this record.") from None
        caller.finish(
            decision,
            "workspace.guest.pin",
            PIN,
            pin.pk,
            workspace,
            {"user_id": str(guest_id), "resource_type": pin.resource_type, "resource_id": str(resource_id)},
        )
        return _guest_pins(caller, [pin])[0]


def unpin_guest(user: AppUser, workspace_id: uuid.UUID, pin_id: uuid.UUID, *, now: datetime) -> GuestPin:
    """Close one record to a guest, and end their access once nothing is left for them to see."""
    with reading(user, now) as caller:
        own = caller.own_workspace(workspace_id)
        with caller.elevated():
            guest_id = _pins_of(own).filter(pk=pin_id).values_list("grant__user_id", flat=True).first()
    if guest_id is None:
        raise NotFoundError(NO_PIN)
    with writing(user, now, people=[guest_id], changes_access=True) as caller:
        caller.own_workspace(workspace_id)
        workspace = hold_workspaces(caller, workspace_id)[workspace_id]
        decision = caller.authorize(Action.WORKSPACE_APPOINT, workspace)
        _require_chair(caller, workspace, decision)
        with caller.elevated():
            assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "guest access")
            pin = (
                WorkspaceResourcePin.objects.select_for_update(of=("self", "grant"))
                .select_related("grant")
                .get(pk=pin_id)
            )
            if pin.revoked_at is not None:
                raise ConflictError("This guest can no longer see this record.")
            pin.revoked_at = now
            pin.save(update_fields=["revoked_at"])
            left = open_pins(now).filter(grant=pin.grant).exists()
            if not left and pin.grant.revoked_at is None:
                end_grant(pin.grant, "Nothing left to see.", holder=caller.held[guest_id], by=caller.user, now=now)
                announce_ended(pin.grant)
        caller.finish(decision, "workspace.guest.unpin", PIN, pin.pk, workspace, {"user_id": str(guest_id)})
        return _guest_pins(caller, [pin])[0]


def pinned_records(user: AppUser, *, now: datetime) -> list[PinnedRecord]:
    """What a guest was invited to see."""
    with reading(user, now) as caller:
        if not caller.reach.is_guest:
            return []
        with caller.elevated():
            pins = list(
                open_pins(now)
                .filter(grant_id=caller.reach.grant_id)
                .select_related("workspace", "grant")
                .order_by("created_at", "id")
            )
        caller.disclose(PIN, [pin.pk for pin in pins])
        return [
            PinnedRecord(pin, pin.workspace.name, pin.expires_at, *_record(caller, pin.resource_type, pin.resource_id))
            for pin in pins
        ]
