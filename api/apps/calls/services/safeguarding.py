"""Two vetted adults watch over every call with a minor. Without them nobody hears or sees anybody."""

from __future__ import annotations

from datetime import datetime
from itertools import combinations

from django.conf import settings

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import KINDS_FOR_ROOM, CallState, MeetingKind, ParticipantState
from apps.calls.models import CallSession
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser, SafeguardingAppointmentApproval
from apps.identity.services.custody import refuse_own_appointee
from apps.messaging.domain.chat_rules import Capacity
from apps.messaging.models import ChatRoom
from apps.messaging.services.chat.removals import standing_of
from apps.platform.domain.errors import PermissionDeniedError


def _needs_two_adults(kind: MeetingKind) -> bool:
    """No other kind of call lets a minor in, which the database checks as well."""
    return kind == MeetingKind.SAFEGUARDED_MINOR


def is_watched_over(call: CallSession) -> bool:
    return _needs_two_adults(call.kind)


def is_switched_off(kind: MeetingKind) -> bool:
    return _needs_two_adults(kind) and not settings.ENABLE_CALLS_WITH_MINORS


def takes_calls(room: ChatRoom) -> bool:
    return not all(is_switched_off(kind) for kind in KINDS_FOR_ROOM[room.kind])


def refuse_switched_off(kind: MeetingKind) -> None:
    if is_switched_off(kind):
        raise PermissionDeniedError(
            "Calls are not available in this conversation.", details={"policy_id": "pol.call.switched_off"}
        )


def _are_independent(first: AppUser, second: AppUser, now: datetime) -> bool:
    try:
        refuse_own_appointee(first, second, Action.CHAT_SAFEGUARD, now=now)
    except PermissionDeniedError:
        return False
    return True


def supervisors_present(call: CallSession, now: datetime) -> list[AppUser]:
    """Connected adults who are in the conversation to watch over it. Being entitled to it means that their clearance
    is live and reaches the organization, the minor's school or the minor."""
    connected = call.participants.filter(state=ParticipantState.CONNECTED.value).values("user")
    members = list(
        call.chat_room.participants.filter(left_at__isnull=True, capacity=Capacity.SUPERVISOR.value, user__in=connected)
    )
    entitled = standing_of(call.chat_room, members, now).entitled
    vetted = SafeguardingAppointmentApproval.objects.filter(
        target_user__in=entitled, status=SafeguardingAppointmentApproval.Status.CONSUMED
    )
    return list(AppUser.objects.filter(pk__in=vetted.values("target_user")).order_by("pk"))


def has_two_adults(call: CallSession, now: datetime) -> bool:
    """Two who did not appoint each other. Call with system rights."""
    return any(_are_independent(*pair, now) for pair in combinations(supervisors_present(call, now), 2))


def _let_the_others_in(call: CallSession, now: datetime) -> None:
    for person in call.participants.filter(state=ParticipantState.WAITING_FOR_SUPERVISORS.value):
        if call.waiting_room_enabled and person.admitted_at is None:
            person.state = ParticipantState.WAITING_ROOM.value
            person.save(update_fields=["state"])
        else:
            person.let_in(now)


def check_supervision(call: CallSession, now: datetime) -> bool:
    """Starts, pauses or resumes the call by who watches over it. False when it has to end. Call holding it."""
    if not call.is_active:
        return True
    if not is_watched_over(call):
        connected = call.participants.filter(state=ParticipantState.CONNECTED.value)
        if call.state == CallState.RINGING and connected.exists():
            call.go_live(now)
        return True
    deadline = call.safeguarding_grace_deadline_at
    if deadline is not None and now >= deadline:
        return False
    has_two = has_two_adults(call, now)
    if call.state == CallState.LIVE and not has_two:
        if (
            call.safeguarding_pause_count >= rules.MAX_PAUSES
            or call.safeguarding_pause_total_seconds >= rules.MAX_PAUSE_SECONDS
        ):
            return False
        call.pause(now)
    elif call.state != CallState.LIVE and has_two:
        call.go_live(now)
        _let_the_others_in(call, now)
    return True
