"""What finance may do with an event, by what missions know about it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from django.db import transaction

from apps.finance.adapters import Gateways
from apps.finance.services import budget_lines
from apps.identity.models import ScopeNode
from apps.missions import models as m
from apps.missions.domain.enums import PhaseCommand
from apps.missions.services import events
from apps.platform.domain.errors import ConflictError
from apps.platform.services.lock_order import LockOrderViolationError, LockRank, assert_lock_rank
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import Treasury, new_event, new_treasury
from tests.finance.support import at as version
from tests.missions.support import REASON, Programme, now, seen

pytestmark = pytest.mark.django_db


def _treasury(event: m.ProgrammeEvent) -> Treasury:
    with rls_transaction(SYSTEM_CONTEXT):
        node = ScopeNode.objects.get(pk=event.pk)
    return new_treasury(node)


def _complete(programme: Programme, event: m.ProgrammeEvent) -> None:
    for command in (PhaseCommand.PLAN, PhaseCommand.CONFIRM, PhaseCommand.START, PhaseCommand.COMPLETE):
        programme.move(command, event)


def _cancel_trip(programme: Programme) -> None:
    programme.move(PhaseCommand.CANCEL)


def _cancel_visit(programme: Programme) -> None:
    programme.move(PhaseCommand.CANCEL, programme.visit)


def _archive_trip(programme: Programme) -> None:
    events.archive_event(programme.coordinator, programme.trip.pk, REASON, seen(programme.trip), now=now())


@pytest.mark.parametrize("close", [_cancel_trip, _cancel_visit, _archive_trip])
def test_a_closed_event_takes_no_new_money_and_still_gives_records_back(
    programme: Programme, close: Callable[[Programme], None]
) -> None:
    treasury = _treasury(programme.visit)
    line = treasury.line()
    close(programme)
    with pytest.raises(ConflictError, match="closed"):
        treasury.line()
    with pytest.raises(ConflictError, match="closed"):
        treasury.record()
    archived = budget_lines.archive_line(treasury.budgeter, line.pk, REASON, expected=version(1), now=now())
    assert archived.archived_at is not None


def test_a_cancelled_visit_leaves_the_money_of_its_trip_open(programme: Programme) -> None:
    _cancel_visit(programme)
    assert _treasury(programme.trip).line().event_id == programme.trip.pk


def test_a_visit_that_took_place_is_still_paid_for_after_its_trip_is_cancelled(programme: Programme) -> None:
    treasury = _treasury(programme.visit)
    _complete(programme, programme.visit)
    _cancel_trip(programme)
    assert treasury.record().event_id == programme.visit.pk
    _archive_trip(programme)
    with pytest.raises(ConflictError, match="closed"):
        treasury.record()


def test_an_event_registered_only_for_access_keeps_its_finances(programme: Programme) -> None:
    event = new_event("Registered by hand")
    assert new_treasury(event).line().event_id == event.pk
    names = {one.name for one in Gateways.events.get_many([event.pk, programme.trip.pk]).values()}
    assert names == {event.name, programme.trip.title}


@pytest.mark.parametrize("part", ["trip", "visit"])
def test_holding_an_event_names_its_place_in_the_lock_order(programme: Programme, part: str) -> None:
    event: Any = getattr(programme, part)
    with transaction.atomic():
        assert Gateways.events.hold(event.pk) is not None
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "financial record")
    with transaction.atomic():
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "financial record")
        with pytest.raises(LockOrderViolationError):
            Gateways.events.hold(event.pk)
