"""Who is acting in encrypted chat, and which rooms their chosen access opens.

A person's own access decides what they find. The server then writes with system rights while still naming them, so the
guards in the database know who acted. Locks follow ``apps.platform.services.lock_order``: accounts, devices and key
packages, rooms, the key log, then the audit event.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from django.db.models import F, Q, QuerySet

from apps.beneficiaries.services.access import own_record_ids
from apps.identity.domain.policy import RULES, Action, AuthorizationContext, GrantFacts, PolicyDecision
from apps.identity.domain.roles import SAFEGUARDING_CLEARED_ROLES, SensitivityTier
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize, load_actor, require_current
from apps.identity.services.compartments import bound_compartment
from apps.identity.services.locking import hold_accounts, lock_accounts
from apps.identity.services.place_rules import access_has_ended
from apps.messaging.domain.chat_rules import Capacity
from apps.messaging.models import ChatRoom, ChatRoomParticipant
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.rls import ActorContext, rls_transaction
from apps.workspaces.domain.sharing import LinkKind, LinkStatus
from apps.workspaces.models import CrossCommitteeCollaborationLink

ROOM_NOT_FOUND = "Conversation not found."
WATCHED_OVER = (Capacity.BENEFICIARY.value, Capacity.GUARDIAN.value)


def clears_safeguarding(grant: GrantFacts) -> bool:
    return grant.has_safeguarding_grant or grant.role in SAFEGUARDING_CLEARED_ROLES


def safeguarding_context(now: datetime) -> AuthorizationContext:
    """What handling a report asks of someone's access, in the policy's terms."""
    return AuthorizationContext(now=now, sensitivity=SensitivityTier.SAFEGUARDING)


def open_agreements(now: datetime) -> QuerySet[CrossCommitteeCollaborationLink]:
    """Agreements between two committees to talk that are in force."""
    return CrossCommitteeCollaborationLink.objects.filter(
        link_type=LinkKind.JOINT_CHANNEL.value,
        status=LinkStatus.ACTIVE.value,
        expires_at__gt=now,
        source_committee__archived_at__isnull=True,
        target_committee__archived_at__isnull=True,
    )


@dataclass(frozen=True, slots=True)
class ChatCaller:
    user: AppUser
    now: datetime
    context: ActorContext
    grant: GrantFacts

    @contextmanager
    def elevated(self) -> Iterator[None]:
        with rls_transaction(self.context.as_system()):
            yield

    def decision(self, action: Action = Action.CHAT_USE) -> PolicyDecision:
        """For work in a room the person was shown to be in, whose own scope says nothing about their role."""
        rule = RULES[action]
        if self.grant.role not in rule.roles or self.grant.is_resource_pinned:
            raise PermissionDeniedError(rule.refusal, details={"policy_id": rule.policy_id})
        return PolicyDecision(allowed=True, policy_id=rule.policy_id, refusal=None, grant=self.grant)

    def safeguard(self) -> PolicyDecision:
        return authorize(self.user, Action.CHAT_SAFEGUARD, safeguarding_context(self.now))

    def memberships(self) -> QuerySet[ChatRoomParticipant]:
        """The rooms the person is in under the access they act with, as the database's own rule has it."""
        own = ChatRoomParticipant.objects.filter(
            user=self.user,
            left_at__isnull=True,
            via_scope_type=self.grant.scope.kind.value,
            via_scope_id=self.grant.scope.scope_id,
        )
        if self.grant.is_resource_pinned or access_has_ended(self.grant.role, self.grant.scope.scope_id):
            return own.none()
        # The other committee is in the room only while the two agree to talk.
        with self.elevated():
            agreed = set(open_agreements(self.now).values_list("pk", flat=True))
        own = own.filter(
            Q(room__collaboration_link__isnull=True)
            | Q(room__scope_id=F("via_scope_id"))
            | Q(room__collaboration_link__in=agreed)
        )
        # Access as a graduate names a record without making it theirs, and outlives the link to their account.
        own = own.filter(
            ~Q(capacity=Capacity.BENEFICIARY.value) | Q(room__beneficiary__in=own_record_ids(self.user.pk))
        )
        if not clears_safeguarding(self.grant):
            own = own.filter(
                ~Q(room__sensitivity_tier=SensitivityTier.SAFEGUARDING.value) | Q(capacity__in=WATCHED_OVER)
            )
        return own

    def membership(self, room_id: uuid.UUID) -> ChatRoomParticipant:
        """A room someone is not in reads like one that does not exist."""
        self.decision()
        found = self.memberships().filter(room_id=room_id).select_related("room").first()
        if found is None:
            raise NotFoundError(ROOM_NOT_FOUND)
        return found

    def record(
        self,
        action: str,
        resource_type: str,
        resource_id: object,
        decision: PolicyDecision,
        *,
        is_safeguarding: bool = False,
        **metadata: str | int | bool,
    ) -> None:
        marked = {"sensitivity": SensitivityTier.SAFEGUARDING.value} if is_safeguarding else {}
        record_audit_event(
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            outcome="success",
            actor_id=self.user.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={**metadata, **marked},
        )


def _acting_grant(user: AppUser, now: datetime) -> GrantFacts:
    grant = next((held for held in load_actor(user).grants if held.is_live(now)), None)
    if grant is None:
        raise PermissionDeniedError("Your access has ended.")
    return grant


@contextmanager
def reading(user: AppUser, now: datetime) -> Iterator[ChatCaller]:
    with bound_compartment(user) as context, rls_transaction(context):
        yield ChatCaller(user, now, context, _acting_grant(user, now))


@contextmanager
def writing(
    user: AppUser, now: datetime, *, people: Iterable[uuid.UUID] = (), alone: bool = False
) -> Iterator[ChatCaller]:
    """``people`` are the others whose access must not change meanwhile. ``alone``: nobody else may hold the account of
    the person acting either, for work that counts what belongs to them."""
    with bound_compartment(user) as context, rls_transaction(context):
        with rls_transaction(context.as_system()):
            if alone:
                account = lock_accounts(user.pk).get(user.pk)
            else:
                hold_accounts(user.pk, *people)
                account = AppUser.objects.filter(pk=user.pk).first()
        current = require_current(user, account)
        yield ChatCaller(current, now, context, _acting_grant(current, now))


def lock_rooms(*room_ids: uuid.UUID) -> dict[uuid.UUID, ChatRoom]:
    """In order of id. Call with system rights, once the person was shown to reach each room."""
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "chat rooms", names=room_ids)
    rows = ChatRoom.objects.select_for_update(no_key=True).filter(pk__in=room_ids).order_by("pk")
    return {row.pk: row for row in rows}


def lock_room(caller: ChatCaller, room_id: uuid.UUID) -> tuple[ChatRoom, ChatRoomParticipant]:
    """The room, locked, once the person is shown to be in it. Asked again under the lock, which whoever takes them
    out of it needs as well."""
    caller.membership(room_id)
    with caller.elevated():
        room = lock_rooms(room_id)[room_id]
    membership = caller.membership(room_id)
    return room, membership
