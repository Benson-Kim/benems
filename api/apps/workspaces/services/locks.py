"""How every committee service works: who is acting, which locks to take and how to finish.

A person's own access decides what they find. The server then writes with system rights while still naming them, so
the guards in the database know who acted.

Locks follow ``apps.platform.services.lock_order``: accounts, the committee's registered scope, the committees by id,
grants and seats, then motions, links and windows, and the audit event last. Every change to a committee's seats,
motions, votes and recusals holds the committee itself, so the people who may vote cannot change during a count.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.db.models import Model, QuerySet

from apps.identity.domain.policy import RULES, Action, AuthorizationContext, PolicyDecision, ScopeRef
from apps.identity.domain.roles import ScopeType, SensitivityTier
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize, load_actor, require_current
from apps.identity.services.compartments import bound_compartment
from apps.identity.services.locking import hold_accounts, lock_accounts
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.rls import ActorContext, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.workspaces.models import CommitteeMembership, CommitteeWorkspace
from apps.workspaces.services.access import Reach, own_seat, reach_of

WORKSPACE = "committee_workspace"
MEMBERSHIP = "committee_membership"
PIN = "committee_guest_pin"
LINK = "committee_link"
MOTION = "committee_motion"
RECUSAL = "committee_recusal"
WINDOW = "school_activity_window"
CONTACT = "beneficiary_contact"
NOT_FOUND = "Committee not found."


def committee_scope(workspace: CommitteeWorkspace) -> ScopeRef:
    return ScopeRef(ScopeType.COMMITTEE, workspace.pk)


@dataclass(frozen=True, slots=True)
class Caller:
    user: AppUser
    now: datetime
    context: ActorContext
    reach: Reach
    # Everyone whose account is held until this work commits, by id.
    held: Mapping[uuid.UUID, AppUser] = field(default_factory=dict)

    @contextmanager
    def elevated(self) -> Iterator[None]:
        with rls_transaction(self.context.as_system()):
            yield

    def authorize(self, action: Action, workspace: CommitteeWorkspace) -> PolicyDecision:
        parent = workspace.parent_workspace_id
        return authorize(
            self.user,
            action,
            AuthorizationContext(
                now=self.now,
                required_scope=committee_scope(workspace),
                scope_ancestors=(ScopeRef(ScopeType.COMMITTEE, parent),) if parent else (),
            ),
        )

    def authorize_guest(self, action: Action) -> PolicyDecision:
        """For work on a record pinned to a guest, whose access covers no scope. The caller has checked the pin."""
        return PolicyDecision(
            allowed=True,
            policy_id=f"{RULES[action].policy_id}:pinned",
            refusal=None,
            grant=next(grant for grant in load_actor(self.user).grants if grant.is_live(self.now)),
        )

    def find_workspace(self, workspace_id: uuid.UUID) -> CommitteeWorkspace:
        """A committee the person may know of. One they may not reads like one that does not exist."""
        workspace = CommitteeWorkspace.objects.filter(self.reach.workspaces(), pk=workspace_id).first()
        if workspace is None:
            raise NotFoundError(NOT_FOUND)
        return workspace

    def own_workspace(self, workspace_id: uuid.UUID) -> CommitteeWorkspace:
        """A committee whose motions and other records are open to the person."""
        workspace = self.find_workspace(workspace_id)
        if workspace.pk not in self.reach.committee_ids:
            raise PermissionDeniedError(
                "Only the people on this committee can open its records.",
                details={"policy_id": "pol.workspace.members-only"},
            )
        return workspace

    def seat(self, workspace: CommitteeWorkspace) -> CommitteeMembership:
        found = own_seat(self.user, workspace.pk, self.reach, self.now)
        if found is None:
            raise PermissionDeniedError(
                "Only the people who sit on this committee can do this.",
                details={"policy_id": "pol.workspace.members-only"},
            )
        return found

    def disclose(self, resource_type: str, ids: Iterable[uuid.UUID]) -> None:
        """Count what is about to be returned towards the caller's reading limits, which may refuse it."""
        found = tuple(ids)
        if found:
            guard_sensitive_read(actor_id=self.user.pk, resource_type=resource_type, record_ids=found, now=self.now)

    def finish(
        self,
        decision: PolicyDecision,
        action: str,
        resource_type: str,
        resource_id: uuid.UUID,
        workspace: CommitteeWorkspace,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        self.disclose(resource_type, [resource_id])
        marked = {"sensitivity": SensitivityTier.SAFEGUARDING.value} if workspace.is_safeguarding_compartment else {}
        record_audit_event(
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            outcome="success",
            actor_id=self.user.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"workspace_id": str(workspace.pk), **(metadata or {}), **marked},
        )


@contextmanager
def reading(user: AppUser, now: datetime) -> Iterator[Caller]:
    with bound_compartment(user) as context, rls_transaction(context):
        yield Caller(user, now, context, reach_of(user, now))


@contextmanager
def writing(
    user: AppUser, now: datetime, *, people: Iterable[uuid.UUID] = (), changes_access: bool = False
) -> Iterator[Caller]:
    """``people`` are the others whose accounts are held. ``changes_access``: the work gives or ends someone's access,
    so nobody else may hold the accounts meanwhile."""
    wanted = {user.pk, *people}
    with bound_compartment(user) as context, rls_transaction(context):
        with rls_transaction(context.as_system()):
            if changes_access:
                accounts = lock_accounts(*wanted)
            else:
                hold_accounts(*wanted)
                accounts = {account.pk: account for account in AppUser.objects.filter(pk__in=wanted)}
        current = require_current(user, accounts.get(user.pk))
        yield Caller(current, now, context, reach_of(current, now), accounts)


def hold_workspaces(caller: Caller, *ids: uuid.UUID) -> dict[uuid.UUID, CommitteeWorkspace]:
    """Lock committees the person was already shown to reach, in order of id."""
    assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, "committees", names=ids)
    with caller.elevated():
        rows = CommitteeWorkspace.objects.select_for_update(no_key=True).filter(pk__in=ids).order_by("pk")
        return {row.pk: row for row in rows}


def hold_working(caller: Caller, workspace_id: uuid.UUID) -> CommitteeWorkspace:
    """A committee that may still act, held until the transaction ends."""
    workspace = hold_workspaces(caller, workspace_id)[workspace_id]
    require_working(workspace, caller.now)
    return workspace


def require_working(workspace: CommitteeWorkspace, now: datetime) -> None:
    workspace.require_active()
    if workspace.mandate_valid_until is not None and workspace.mandate_valid_until <= now:
        raise ConflictError("The mandate of this working group has ended.")


def lock_record[M: Model](rows: QuerySet[M], record_id: uuid.UUID, what: str) -> M:
    """Call with system rights, once the person was shown to reach the record."""
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, what, names=[(what, record_id)])
    row = rows.select_for_update(of=("self",)).filter(pk=record_id).first()
    if row is None:
        raise NotFoundError(f"{what} not found.")
    return row


def names_of(caller: Caller, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    """People cannot read each other's accounts, so this reads as the system."""
    wanted = {person for person in ids if person is not None}
    if not wanted:
        return {}
    with caller.elevated():
        return dict(AppUser.objects.filter(pk__in=wanted).values_list("pk", "display_name"))
