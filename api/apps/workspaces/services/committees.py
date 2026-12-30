"""Setting committees up, finding them and closing them."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction

from apps.identity.domain.policy import Action, AuthorizationContext, ScopeRef
from apps.identity.domain.roles import ScopeType, SensitivityTier
from apps.identity.models import AppUser, RoleGrant, ScopeNode
from apps.identity.services.authorization import authorize
from apps.identity.services.compartments import bootstrap_context
from apps.identity.services.locking import lock_accounts
from apps.identity.services.scopes import hold_scope, register_record_scope
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.text import fold_label
from apps.platform.records import VersionGuard
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import MIN_QUORUM, GovernanceKind
from apps.workspaces.models import CommitteeMembership, CommitteeWorkspace
from apps.workspaces.services.access import clears_safeguarding, holds_live_grant, seats
from apps.workspaces.services.closing import settle_before_closing
from apps.workspaces.services.governance import withdraw_open_motions
from apps.workspaces.services.locks import WORKSPACE, hold_workspaces, reading, writing

BY_NAME = Keyset("workspaces.committees", ("name", "id"))
TAKEN = "Another committee already has this code, address or name."


@dataclass(frozen=True, slots=True)
class WorkspaceDetails:
    code: str
    slug: str
    name: str
    governance_kind: GovernanceKind
    parent_workspace_id: uuid.UUID | None = None
    charter_summary: str = ""
    quorum_count: int = MIN_QUORUM
    requires_dual_control_finance: bool = True
    is_safeguarding_compartment: bool = False
    default_sensitivity_tier: SensitivityTier = SensitivityTier.STANDARD
    mandate_valid_until: datetime | None = None


@dataclass(frozen=True, slots=True)
class OwnWorkspace:
    """One way into a committee: the grant to act under and the seat that came with it."""

    grant: RoleGrant
    workspace: CommitteeWorkspace
    seat: CommitteeMembership | None


def _validate(details: WorkspaceDetails, now: datetime) -> None:
    is_group = details.governance_kind == GovernanceKind.WORKING_GROUP
    if is_group != (details.parent_workspace_id is not None):
        raise ValidationError("A working group belongs to a committee; a board or standing committee stands alone.")
    if is_group != (details.mandate_valid_until is not None):
        raise ValidationError("A working group, and only a working group, needs a date its mandate ends.")
    if details.mandate_valid_until is not None and details.mandate_valid_until <= now:
        raise ValidationError("The mandate must end in the future.")
    if details.governance_kind == GovernanceKind.BOARD and not details.requires_dual_control_finance:
        raise ValidationError("A board always needs a second person for decisions about money.")
    if details.quorum_count < MIN_QUORUM:
        raise ValidationError(f"At least {MIN_QUORUM} members must vote.")


def _scope_without_committee(name: str) -> ScopeNode | None:
    """A committee that access was given to by name before it had a space of its own."""
    node = ScopeNode.objects.filter(
        kind=ScopeType.COMMITTEE.value, name_key=fold_label(name), parent__isnull=True
    ).first()
    return None if node is None or CommitteeWorkspace.objects.filter(pk=node.pk).exists() else node


def create_workspace(actor: AppUser, details: WorkspaceDetails, *, now: datetime) -> CommitteeWorkspace:
    _validate(details, now)
    with reading(actor, now) as caller:
        parent_id = details.parent_workspace_id
        parent = caller.find_workspace(parent_id) if parent_id is not None else None
        if parent is not None and parent.is_safeguarding_compartment and not details.is_safeguarding_compartment:
            raise ValidationError("A working group of a safeguarding committee handles safeguarding cases too.")
        decision = authorize(
            actor,
            Action.WORKSPACE_CREATE,
            AuthorizationContext(now=now, required_scope=ScopeRef(ScopeType.COMMITTEE, parent.pk) if parent else None),
        )
        with caller.elevated():
            existing = _scope_without_committee(details.name) if parent is None else None
            if existing is None:
                scope = register_record_scope(
                    ScopeType.COMMITTEE, details.name, parent_id=parent_id, created_by=actor, actor=actor, now=now
                )
            else:
                lock_accounts(actor.pk)
                hold_scope(existing.pk)
                scope = existing
            if parent is not None:
                hold_workspaces(caller, parent.pk)[parent.pk].require_active()
                if parent.governance_kind == GovernanceKind.WORKING_GROUP:
                    raise ValidationError("A working group cannot have working groups of its own.")
            assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, "committees", step=1)
            tier = (
                SensitivityTier.SAFEGUARDING
                if details.is_safeguarding_compartment
                else (details.default_sensitivity_tier)
            )
            try:
                with transaction.atomic():
                    workspace = CommitteeWorkspace.objects.create(
                        id=scope.pk,
                        code=details.code.strip().upper(),
                        slug=details.slug.strip().lower(),
                        name=scope.name,
                        governance_kind=details.governance_kind.value,
                        parent_workspace=parent,
                        charter_summary=details.charter_summary.strip(),
                        quorum_count=details.quorum_count,
                        requires_dual_control_finance=details.requires_dual_control_finance,
                        is_safeguarding_compartment=details.is_safeguarding_compartment,
                        default_sensitivity_tier=tier.value,
                        mandate_valid_until=details.mandate_valid_until,
                        created_at=now,
                        updated_at=now,
                    )
            except IntegrityError:
                raise ConflictError(TAKEN) from None
        caller.finish(
            decision,
            "workspace.create",
            WORKSPACE,
            workspace.pk,
            workspace,
            {"governance_kind": workspace.governance_kind, "scope_existed": existing is not None},
        )
    return workspace


def get_workspace(user: AppUser, workspace_id: uuid.UUID, *, now: datetime) -> CommitteeWorkspace:
    with reading(user, now) as caller:
        return caller.find_workspace(workspace_id)


def list_workspaces(user: AppUser, *, cursor: str | None, limit: int, now: datetime) -> CursorPage[CommitteeWorkspace]:
    with reading(user, now) as caller:
        rows = CommitteeWorkspace.objects.filter(caller.reach.workspaces())
        return cursor_page(rows, BY_NAME, cursor=cursor, limit=limit)


def own_workspaces(user: AppUser, *, now: datetime) -> list[OwnWorkspace]:
    """Every committee the person can act in, whichever grant they have chosen, so that they can choose one."""
    with rls_transaction(bootstrap_context(user)):
        grants = {
            grant.pk: grant
            for grant in RoleGrant.objects.filter(
                holds_live_grant(now, prefix=""), user=user, scope_type=ScopeType.COMMITTEE.value
            )
        }
    with rls_transaction(SYSTEM_CONTEXT):
        spaces = CommitteeWorkspace.objects.in_bulk({grant.scope_id for grant in grants.values() if grant.scope_id})
        held = {seat.role_grant_id: seat for seat in seats(now).filter(role_grant__in=grants)}
    found = [
        OwnWorkspace(grant, spaces[grant.scope_id], held.get(grant.pk))
        for grant in grants.values()
        if grant.scope_id in spaces
        and (clears_safeguarding(grant) or not spaces[grant.scope_id].is_safeguarding_compartment)
    ]
    return sorted(found, key=lambda item: (item.workspace.name, item.grant.created_at, item.grant.pk))


def archive_workspace(
    actor: AppUser, workspace_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime
) -> CommitteeWorkspace:
    with writing(actor, now) as caller:
        caller.find_workspace(workspace_id)
        workspace = hold_workspaces(caller, workspace_id)[workspace_id]
        decision = caller.authorize(Action.WORKSPACE_CREATE, workspace)
        expected.check(workspace.version)
        with caller.elevated():
            # A group the person may not know of keeps working, and a refusal would tell them of it
            groups = CommitteeWorkspace.objects.filter(caller.reach.workspaces(), parent_workspace=workspace)
            if groups.filter(archived_at__isnull=True).exists():
                raise ConflictError("This committee still has working groups. Close them first.")
            workspace.archive(caller.user, reason, now)
        withdrawn = [str(pk) for pk in withdraw_open_motions(caller, workspace)]
        settled = settle_before_closing(caller, workspace)
        caller.finish(
            decision,
            "workspace.archive",
            WORKSPACE,
            workspace.pk,
            workspace,
            ({"withdrawn_motions": withdrawn} if withdrawn else {}) | settled,
        )
    return workspace
