"""What the grant someone chose opens among the committees.

Row-level security states the same rules for the database. These decide first, so that a refusal can be explained and
so that work done as the system stays within them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.db.models import Q, QuerySet

from apps.identity.domain.policy import RULES, Action, GrantFacts
from apps.identity.domain.roles import SAFEGUARDING_CLEARED_ROLES, Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import load_actor
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import Office
from apps.workspaces.domain.sharing import LinkKind, LinkStatus, ResourceType
from apps.workspaces.models import (
    CommitteeMembership,
    CommitteeWorkspace,
    CrossCommitteeCollaborationLink,
    WorkspaceResourcePin,
)

OVERSEERS = frozenset({Role.SYSTEM_ADMIN, Role.ACCESS_ADMINISTRATOR, Role.LEADERSHIP_COORDINATOR})
WORKERS = RULES[Action.WORKSPACE_TAKE_PART].roles
MEMBERS = WORKERS | {Role.COMMITTEE_OBSERVER}


@dataclass(frozen=True, slots=True)
class Reach:
    grant_id: uuid.UUID | None = None
    # Ordinary committees, across the organization: that they exist and who sits on them.
    oversees: bool = False
    oversees_safeguarding: bool = False
    # Committees whose own records are open.
    committee_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)
    # A safeguarding committee this grant clears without a seat on it.
    cleared_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)
    is_guest: bool = False

    def workspaces(self) -> Q:
        ordinary = Q(is_safeguarding_compartment=False)
        named = Q(pk__in=self.committee_ids | self.cleared_ids)
        return (
            named
            | (ordinary if self.oversees else Q(pk__in=[]))
            | (~ordinary if self.oversees_safeguarding else Q(pk__in=[]))
        )

    def records(self, kind: ResourceType, now: datetime) -> Q:
        """Records of the person's own committees, those shared with them, and those pinned to a guest's access."""
        with rls_transaction(SYSTEM_CONTEXT):
            shown = set(active_links(now).filter(resource_type=kind.value, target_committee__in=self.committee_ids))
            ids = {link.resource_id for link in shown}
            if self.is_guest:
                ids |= set(self.pins(kind, now).values_list("resource_id", flat=True))
        return Q(workspace__in=self.committee_ids) | Q(pk__in=ids)

    def pins(self, kind: ResourceType, now: datetime) -> QuerySet[WorkspaceResourcePin]:
        return open_pins(now).filter(grant_id=self.grant_id, resource_type=kind.value)


def open_pins(now: datetime) -> QuerySet[WorkspaceResourcePin]:
    return WorkspaceResourcePin.objects.filter(revoked_at__isnull=True, expires_at__gt=now)


def active_links(now: datetime) -> QuerySet[CrossCommitteeCollaborationLink]:
    return CrossCommitteeCollaborationLink.objects.filter(
        status=LinkStatus.ACTIVE.value,
        link_type=LinkKind.RESOURCE.value,
        expires_at__gt=now,
        source_committee__archived_at__isnull=True,
    )


def clears_safeguarding(grant: GrantFacts | RoleGrant) -> bool:
    return grant.has_safeguarding_grant or grant.role in SAFEGUARDING_CLEARED_ROLES


def reach_of(user: AppUser, now: datetime) -> Reach:
    """What the one grant the person acts under opens. Call inside their compartment."""
    grant = next((held for held in load_actor(user).grants if held.is_live(now)), None)
    if grant is None:
        return Reach()
    if grant.is_resource_pinned:
        return Reach(grant_id=grant.grant_id, is_guest=grant.role == Role.EXTERNAL_GUEST)
    if grant.scope.kind == ScopeType.ORGANIZATION:
        return Reach(
            grant_id=grant.grant_id, oversees=grant.role in OVERSEERS, oversees_safeguarding=clears_safeguarding(grant)
        )
    if grant.scope.kind != ScopeType.COMMITTEE or grant.scope.scope_id is None:
        return Reach(grant_id=grant.grant_id)
    own = grant.scope.scope_id
    with rls_transaction(SYSTEM_CONTEXT):
        is_compartment = CommitteeWorkspace.objects.filter(pk=own, is_safeguarding_compartment=True).exists()
        below = (
            CommitteeWorkspace.objects.filter(parent_workspace=own, is_safeguarding_compartment=False)
            if grant.include_descendants
            else CommitteeWorkspace.objects.none()
        )
        groups = set(below.values_list("pk", flat=True))
    opened = {own} if clears_safeguarding(grant) or not is_compartment else set()
    return Reach(
        grant_id=grant.grant_id,
        committee_ids=frozenset(opened | groups) if grant.role in MEMBERS else frozenset(),
        cleared_ids=frozenset(opened) if is_compartment else frozenset(),
    )


def hidden_committees(user: AppUser, now: datetime) -> QuerySet[CommitteeWorkspace, dict[str, Any]]:
    """Safeguarding committees the grant the person acts under does not clear, so no list may name them."""
    hidden = CommitteeWorkspace.objects.filter(is_safeguarding_compartment=True)
    return hidden.exclude(reach_of(user, now).workspaces()).values("pk")


def grant_not_ended(now: datetime, prefix: str = "role_grant__") -> Q:
    """Also true of a grant that starts after ``now``: someone who waited for a lock holds an earlier time than the
    person they waited for, and what that person gave is not over."""
    return (
        Q(**{f"{prefix}revoked_at__isnull": True})
        & (Q(**{f"{prefix}valid_until__isnull": True}) | Q(**{f"{prefix}valid_until__gt": now}))
        & Q(
            **{
                f"{prefix}user__is_active": True,
                f"{prefix}user__deactivated_at__isnull": True,
                f"{prefix}user__recovery_pending": False,
            }
        )
    )


def holds_live_grant(now: datetime, prefix: str = "role_grant__") -> Q:
    """The access behind a seat counts now. A grant can end without anyone closing the seat."""
    return grant_not_ended(now, prefix) & Q(**{f"{prefix}valid_from__lte": now})


def seats(now: datetime) -> QuerySet[CommitteeMembership]:
    """Everyone who sits on a committee now."""
    return CommitteeMembership.objects.filter(holds_live_grant(now), ended_at__isnull=True)


def own_seat(user: AppUser, workspace_id: uuid.UUID, reach: Reach, now: datetime) -> CommitteeMembership | None:
    """The person's seat, if the grant they act under is the one it came with."""
    with rls_transaction(SYSTEM_CONTEXT):
        return seats(now).filter(user=user, workspace_id=workspace_id, role_grant_id=reach.grant_id).first()


def holds_office(seat: CommitteeMembership | None, *offices: Office) -> bool:
    return seat is not None and Office(seat.office) in offices
