"""Cutting someone off at once.

Two things happen together, and neither waits for the other: the media server is told to drop the connection, and
everyone else is told of the keys they need. Their devices stop sending until they hold those. Someone who lost their
place in the conversation cannot open what follows, even if the media server fails to drop them. Someone who was only
taken out of the call keeps the keys of the conversation, so for them the watch over calls goes on dropping them.
"""

from __future__ import annotations

from datetime import datetime

from apps.calls.domain.call_rules import ParticipantState
from apps.calls.models import CallParticipant, CallSession
from apps.calls.services.enforcement import follow_after_commit
from apps.calls.services.settling import settle_call, shut_out


def cut_off_person(call: CallSession, person: CallParticipant, state: ParticipantState, now: datetime) -> None:
    """Call holding the call, with system rights."""
    if person.state in {ParticipantState.KICKED, ParticipantState.EVICTED}:
        return
    identity = person.identity
    shut_out(call, person, state, now)
    follow_after_commit(call, [identity, *settle_call(call, now)])
