"""Finding a call and holding it. A call opens to the people of its conversation, under the access that lets them in.

Locks follow ``apps.platform.services.lock_order``: accounts and devices, then the conversation, then the call. Whoever
changes a call or anyone in it holds the call first.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from apps.calls.domain.call_rules import CallRole, MeetingKind
from apps.calls.domain.errors import CallEndedError
from apps.calls.models import SUBJECT, CallParticipant, CallSession
from apps.identity.domain.policy import PolicyDecision
from apps.identity.domain.roles import SensitivityTier
from apps.identity.models import AppUser
from apps.messaging.models import ChatRoomParticipant
from apps.messaging.services.chat.access import ChatCaller, writing
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.sensitive_reads import guard_sensitive_read

NOT_FOUND = "Call not found."


def is_sensitive(call: CallSession) -> bool:
    """A call that would rather end than go on with someone in it who must not be."""
    return call.kind == MeetingKind.SAFEGUARDED_MINOR or call.chat_room.sensitivity_tier != SensitivityTier.STANDARD


def lock_call(call_id: uuid.UUID) -> CallSession | None:
    """Call with system rights."""
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "calls", step=1, names=[call_id])
    return (
        CallSession.objects.select_for_update(of=("self",))
        .select_related("chat_room", "chat_room__beneficiary")
        .filter(pk=call_id)
        .first()
    )


def find_call(caller: ChatCaller, call_id: uuid.UUID) -> tuple[CallSession, ChatRoomParticipant]:
    """A call of a conversation someone is not in reads like one that does not exist."""
    call = CallSession.objects.filter(pk=call_id).select_related("chat_room").first()
    if call is None:
        raise NotFoundError(NOT_FOUND)
    try:
        return call, caller.membership(call.chat_room_id)
    except NotFoundError:
        raise NotFoundError(NOT_FOUND) from None


def count_read(caller: ChatCaller, *call_ids: uuid.UUID) -> None:
    guard_sensitive_read(actor_id=caller.user.pk, resource_type=SUBJECT, record_ids=call_ids, now=caller.now)


@dataclass(frozen=True, slots=True)
class InCall:
    """Someone acting on a call they hold."""

    caller: ChatCaller
    call: CallSession
    membership: ChatRoomParticipant
    decision: PolicyDecision

    @property
    def now(self) -> datetime:
        return self.caller.now

    def me(self) -> CallParticipant | None:
        return self.call.participants.filter(user=self.caller.user).first()

    def record(self, action: str, **metadata: str | int | bool) -> None:
        self.caller.record(
            f"calls.{action}",
            SUBJECT,
            self.call.pk,
            self.decision,
            is_safeguarding=self.call.chat_room.sensitivity_tier == SensitivityTier.SAFEGUARDING,
            **metadata,
        )


@contextmanager
def acting_in(
    user: AppUser, call_id: uuid.UUID, now: datetime, *, even_if_ended: bool = False, is_shown: bool = True
) -> Iterator[InCall]:
    """Holds the call. The block runs under the person's own access; what it changes takes ``caller.elevated()``.

    ``is_shown`` says that the call is part of the answer. That counts as a read, which waits for the person's other
    reads, so it comes after every other lock and before anything is written to the audit log."""
    with writing(user, now) as caller:
        decision = caller.decision()
        find_call(caller, call_id)
        with caller.elevated():
            call = lock_call(call_id)
        _, membership = find_call(caller, call_id)
        if call is None:
            raise NotFoundError(NOT_FOUND)
        if call.ended_at is not None and not even_if_ended:
            raise CallEndedError()
        if is_shown:
            count_read(caller, call_id)
        yield InCall(caller, call, membership, decision)


def require_moderator(acting: InCall, *, host_only: bool = False) -> CallParticipant:
    with acting.caller.elevated():
        me = acting.me()
    if me is None or not me.is_moderator or (host_only and me.role != CallRole.HOST):
        raise PermissionDeniedError(
            "Only the host of this call can do this." if host_only else "Only a host of this call can do this.",
            details={"policy_id": "pol.call.moderate"},
        )
    return me
