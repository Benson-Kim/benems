"""Plain values, limits and pure rules of calls, shared by their models, services and API."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from enum import StrEnum

from apps.messaging.domain.chat_rules import RoomKind

TOKEN_LIFE = timedelta(seconds=55)
MAX_TOKEN_SPAN = timedelta(seconds=60)

SUPERVISORS_NEEDED = 2
MAX_PAUSES = 2
MAX_PAUSE_SECONDS = 20

# Above this many people only those invited to speak send sound and pictures.
STAGE_ABOVE = 25
MAX_PEOPLE = 200
# How long a call nobody answered, or one that everybody left, stays open.
UNANSWERED = timedelta(minutes=2)
EMPTY = timedelta(minutes=1)
# How long the others wait for whoever started the call, who still chooses a microphone and a camera.
STARTER_COMES = timedelta(minutes=2)
MAX_AHEAD = timedelta(days=90)

RECORDING_OFFICERS = 2
RECORDING_KEPT = timedelta(days=90)

DIGEST_HEX = 64
MAX_TOPIC = 150
ROOM_NAME_PREFIX = "call-"


class MeetingKind(StrEnum):
    DIRECT = "direct_1to1"
    COMMITTEE = "committee_meeting"
    SCHOOL_LIAISON = "school_liaison"
    DONOR_BRIEFING = "donor_briefing"
    SAFEGUARDED_MINOR = "safeguarded_minor"
    BOARD = "board_governance"


# The first kind is the one a call takes when none is named.
KINDS_FOR_ROOM: Mapping[RoomKind, tuple[MeetingKind, ...]] = {
    RoomKind.DIRECT: (MeetingKind.DIRECT,),
    RoomKind.GRADUATE_SUPPORT: (MeetingKind.SCHOOL_LIAISON,),
    RoomKind.SAFEGUARDED_BENEFICIARY: (MeetingKind.SAFEGUARDED_MINOR,),
    RoomKind.COMMITTEE: (MeetingKind.COMMITTEE, MeetingKind.BOARD),
    RoomKind.STAKEHOLDER: (MeetingKind.DONOR_BRIEFING,),
}


class EncryptionMode(StrEnum):
    END_TO_END = "sframe_e2ee"
    # The media server can hear a recorded call, so everyone in it must agree first.
    RECORDED = "board_governance_recorded"


class CallState(StrEnum):
    SCHEDULED = "scheduled"
    RINGING = "ringing"
    LIVE = "live"
    PAUSED = "safeguarding_paused"
    ENDED = "ended"


ACTIVE_STATES = frozenset({CallState.RINGING, CallState.LIVE, CallState.PAUSED})


class EndedReason(StrEnum):
    BY_HOST = "ended_by_host"
    EVERYONE_LEFT = "everyone_left"
    NOT_ANSWERED = "not_answered"
    CHAPERONE_MINIMUM_LOST = "chaperone_minimum_lost"
    MEDIA_UNREACHABLE = "media_server_unreachable"
    REMOVAL_FAILED = "removal_failed"
    CANCELLED = "cancelled"


class CallRole(StrEnum):
    HOST = "host"
    CO_HOST = "co_host"
    SUPERVISOR = "supervisor"
    PARTICIPANT = "participant"
    GUEST = "guest"


MODERATORS = frozenset({CallRole.HOST, CallRole.CO_HOST})
ALWAYS_ON_STAGE = MODERATORS | {CallRole.SUPERVISOR}


class ParticipantState(StrEnum):
    WAITING_ROOM = "waiting_room"
    WAITING_FOR_SUPERVISORS = "waiting_for_supervisors"
    ADMITTED = "admitted"
    CONNECTED = "connected"
    LEFT = "left"
    KICKED = "kicked"
    EVICTED = "evicted"


INSIDE = frozenset({ParticipantState.ADMITTED, ParticipantState.CONNECTED})
WAITING = frozenset({ParticipantState.WAITING_ROOM, ParticipantState.WAITING_FOR_SUPERVISORS})
# Nobody comes back from these for the rest of the call.
SHUT_OUT = frozenset({ParticipantState.KICKED, ParticipantState.EVICTED})


class ConsentAction(StrEnum):
    GRANTED = "GRANTED"
    WITHDRAWN = "WITHDRAWN"


class RecordingStatus(StrEnum):
    OFF = "off"
    STARTING = "starting"
    RUNNING = "running"
    STOPPED = "stopped"


def pause_deadline(already_used: int, now: datetime) -> datetime:
    return now + timedelta(seconds=MAX_PAUSE_SECONDS - already_used)


def pause_seconds_used(deadline: datetime, now: datetime) -> int:
    """Of the whole allowance, counting a second that has begun."""
    left = max(0, int((deadline - now).total_seconds()))
    return min(MAX_PAUSE_SECONDS, MAX_PAUSE_SECONDS - left)
