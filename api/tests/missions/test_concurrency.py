"""Rules that must hold when requests arrive together. Every piece of work has its own connection."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from django.db import transaction

from apps.finance.adapters import Gateways
from apps.identity.domain.roles import Role
from apps.identity.models import ScopeNode
from apps.identity.services.grants import disable_user, revoke_role_grant
from apps.missions import models as m
from apps.missions.domain.enums import ApprovalCategory, ApprovalOutcome, EventType, PhaseCommand
from apps.missions.services import approvals, events, missions, retreats, volunteers
from apps.missions.services.packs import prepare_pack
from apps.platform.domain.errors import ConflictError
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.durable_store import FileStore
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.erasure import decide_erasure, request_erasure, run_erasure
from apps.teams.models import TeamMember
from tests.finance.support import new_treasury
from tests.missions.support import (
    ARRIVAL,
    FIRST_RETREAT_DAY,
    REASON,
    Programme,
    at,
    cleared,
    fresh,
    new_programme,
    now,
    open_trip,
    person,
    seen,
)
from tests.teams.support import run_together

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]
ROUNDS = 3
STALE = "PreconditionFailedError"


@pytest.fixture
def plan(transactional_db: None) -> Programme:
    return new_programme()


@pytest.fixture(autouse=True)
def the_audit_chain_stays_whole(transactional_db: None) -> object:
    yield
    assert verify_audit_chain()[1] is None


def _confirm(plan: Programme, assignment: m.VolunteerAssignment) -> Callable[[], object]:
    return partial(volunteers.confirm_volunteer, plan.coordinator, assignment.pk, seen(assignment), now=now())


def _shift(plan: Programme, trip: m.ProgrammeEvent, days: int) -> Callable[[], object]:
    return partial(missions.reschedule_mission, plan.coordinator, trip.pk, seen(trip), shift_days=days, now=now())


def test_a_volunteer_confirmed_twice_at_once_is_booked_once(plan: Programme) -> None:
    other = open_trip(plan.coordinator, starts_on=None, ends_on=None, year=ARRIVAL.year + 1)
    for _ in range(ROUNDS):
        member = plan.member()
        when = {"starts_at": at(ARRIVAL, 8), "ends_at": at(ARRIVAL, 10)}
        both = [plan.propose(member, event, **when) for event in (plan.trip, other)]
        assert sorted(run_together([_confirm(plan, one) for one in both])) == ["ResourceConflictError", "ok"]
        assert sorted(fresh(one).status for one in both) == ["CONFIRMED", "PROPOSED"]


def test_moving_two_programmes_with_the_same_volunteers_never_deadlocks(plan: Programme) -> None:
    other = open_trip(plan.coordinator, starts_on=None, ends_on=None, year=ARRIVAL.year + 1)
    members = [plan.member() for _ in range(4)]
    far = ARRIVAL + timedelta(days=100)
    for index, member in enumerate(members):
        plan.book(member, plan.trip, starts_at=at(ARRIVAL, 8 + index), ends_at=at(ARRIVAL, 9 + index))
    for index, member in enumerate(reversed(members)):
        plan.book(member, other, starts_at=at(far, 8 + index), ends_at=at(far, 9 + index))
    late = plan.member()
    for _ in range(ROUNDS):
        proposed = plan.propose(late, plan.trip, starts_at=at(ARRIVAL, 18), ends_at=at(ARRIVAL, 19))
        outcomes = run_together(
            [
                partial(
                    missions.reschedule_mission,
                    plan.coordinator,
                    plan.trip.pk,
                    seen(plan.trip),
                    shift_days=1,
                    now=now(),
                ),
                partial(missions.reschedule_mission, plan.coordinator, other.pk, seen(other), shift_days=-1, now=now()),
                _confirm(plan, proposed),
            ]
        )
        # The booking may find its programme moved on, but nobody is left waiting for somebody else.
        assert outcomes[:2] == ["ok", "ok"], outcomes
        assert outcomes[2] in {"ok", STALE}, outcomes
        volunteers.release_volunteer(plan.coordinator, proposed.pk, seen(proposed), now=now())


def test_a_booking_and_a_move_of_the_same_programme_take_turns(plan: Programme) -> None:
    for number in range(ROUNDS):
        member = plan.member()
        proposed = plan.propose(member, day_id=plan.days[0].pk, session_id=plan.sessions[0].pk)
        outcomes = run_together([_confirm(plan, proposed), _shift(plan, plan.trip, 1)])
        assert outcomes[1] == "ok"
        assert outcomes[0] in {"ok", STALE}, outcomes
        # Whichever came first, the booking is where the session is now.
        day = FIRST_RETREAT_DAY + timedelta(days=number + 1)
        assert fresh(plan.days[0]).local_date == day
        assert fresh(proposed).starts_at == at(day, 9)


def test_a_member_stays_as_they_are_until_a_record_that_names_them_is_saved(plan: Programme) -> None:
    """Also when the record is written past the services."""
    item, member = plan.item(), plan.member()

    def change_the_member() -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            TeamMember.objects.select_for_update(no_key=True, nowait=True).get(pk=member.pk)

    with rls_transaction(SYSTEM_CONTEXT):
        m.LogisticsItem.objects.filter(pk=item.pk).update(responsible=member)
        assert run_together([change_the_member]) == ["OperationalError"]
    assert run_together([change_the_member]) == ["ok"]


def test_a_pack_being_prepared_loses_the_name_of_someone_who_is_erased_meanwhile(
    plan: Programme, tmp_path: Path, settings: Any
) -> None:
    store = FileStore(tmp_path / "controls")
    settings.RESTORE_CONTROL_DIRECTORY = str(store.root)
    member = plan.member()
    plan.item(responsible_id=member.pk)
    request = request_erasure(person(Role.SYSTEM_ADMIN), "team_member", member.pk, REASON, now=now())
    decide_erasure(person(Role.SYSTEM_ADMIN), request.pk, approve=True, now=now())
    outcome: list[str] = []
    erase = partial(run_erasure, request.pk, store, now=now())
    erasing = threading.Thread(target=lambda: outcome.extend(run_together([erase])))
    with transaction.atomic():
        pack = prepare_pack(cleared(), plan.trip.pk, "Field copy", now=now())
        assert member.name in str(pack.snapshot_json)
        erasing.start()
        erasing.join(timeout=2)
    erasing.join(timeout=60)
    assert outcome == ["ok"]
    with rls_transaction(SYSTEM_CONTEXT):
        assert m.OperationsPackTicket.objects.get(pk=pack.pk).snapshot_json == {}


def test_an_approval_is_never_given_to_a_plan_that_has_moved_on(plan: Programme) -> None:
    for _ in range(ROUNDS):
        version, revision = seen(plan.trip), plan.revision
        decide = partial(
            approvals.decide_plan,
            plan.coordinator,
            plan.trip.pk,
            ApprovalCategory.OPERATIONS,
            ApprovalOutcome.APPROVED,
            version,
            now=now(),
        )
        move = partial(missions.reschedule_mission, plan.coordinator, plan.trip.pk, version, shift_days=1, now=now())
        outcomes = run_together([decide, move])
        assert outcomes[1] == "ok"
        with rls_transaction(SYSTEM_CONTEXT):
            given = m.PlanApproval.objects.filter(event=plan.trip, programme_revision__gt=revision)
            assert not given.exists()


def test_a_trip_gets_one_retreat_and_a_year_one_trip(transactional_db: None) -> None:
    coordinator = person(Role.MISSION_COORDINATOR)
    year = ARRIVAL.year

    def trip(code: str) -> object:
        new = missions.NewMission(
            event=events.NewEvent(EventType.MISSION_TRIP, code), occurrence_code=code, cycle_label=code, cycle_year=year
        )
        return missions.create_mission(coordinator, new, now=now())

    assert sorted(run_together([partial(trip, f"MT-{ARRIVAL.year}-{one}") for one in "AB"])) == [
        "CycleTakenError",
        "ok",
    ]
    with rls_transaction(SYSTEM_CONTEXT):
        made = m.ProgrammeEvent.objects.get()
        assert ScopeNode.objects.filter(kind="EVENT").count() == 1
    retreat = partial(retreats.create_retreat, coordinator, made.pk, seen(made), now=now())
    outcomes = run_together([retreat, retreat])
    assert sorted(outcomes)[1] == "ok"
    with rls_transaction(SYSTEM_CONTEXT):
        assert m.RetreatDay.objects.count() == 3
        assert ScopeNode.objects.filter(kind="RETREAT_DAY").count() == 3


@pytest.mark.parametrize("ending", ["disable", "revoke"])
def test_nothing_is_created_by_someone_whose_access_just_ended(transactional_db: None, ending: str) -> None:
    admin = person(Role.SYSTEM_ADMIN)
    for number in range(ROUNDS):
        coordinator = person(Role.MISSION_COORDINATOR)
        trip = open_trip(coordinator, starts_on=None, ends_on=None, year=2090 + number)
        with rls_transaction(SYSTEM_CONTEXT):
            held = coordinator.role_grants.get()
        end: Callable[[], Any] = (
            partial(disable_user, admin, coordinator.pk, REASON, now=now())
            if ending == "disable"
            else partial(revoke_role_grant, admin, held.pk, REASON, now=now())
        )
        create = partial(retreats.create_retreat, coordinator, trip.pk, seen(trip), now=now())
        outcomes = run_together([create, end])
        assert outcomes[1] == "ok", outcomes
        assert outcomes[0] in {"ok", "PermissionDeniedError", "AuthRequiredError", "NotFoundError"}, outcomes
        with rls_transaction(SYSTEM_CONTEXT):
            made = m.RetreatDay.objects.filter(retreat__parent_event=trip).count()
        assert made == (3 if outcomes[0] == "ok" else 0)
        with pytest.raises(Exception, match=r"."):
            create()


def test_a_payment_and_a_cancellation_take_turns(plan: Programme) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        treasury = new_treasury(ScopeNode.objects.get(pk=plan.trip.pk))
    for _ in range(ROUNDS):
        drafted, approved = treasury.draft(), treasury.approved()
        treasury.fund(approved.amount_minor)
        cancel = partial(plan.move, PhaseCommand.CANCEL)
        outcomes = run_together([cancel, partial(treasury.approve, drafted), partial(treasury.pay, approved)])
        assert outcomes[0] == "ok"
        assert set(outcomes[1:]) <= {"ok", "ConflictError"}, outcomes
        for late in (treasury.draft, partial(treasury.approve, drafted), partial(treasury.pay, approved)):
            with pytest.raises(ConflictError):
                late()
        plan.move(PhaseCommand.REOPEN)


def test_a_cancellation_waits_for_a_payment_under_way(plan: Programme) -> None:
    outcome: list[str] = []
    cancel = partial(plan.move, PhaseCommand.CANCEL)
    cancelling = threading.Thread(target=lambda: outcome.extend(run_together([cancel])))
    with transaction.atomic():
        held = Gateways.events.hold(plan.visit.pk)
        cancelling.start()
        cancelling.join(timeout=2)
        assert held is not None
        assert held.is_open
        assert outcome == []
    cancelling.join(timeout=60)
    assert outcome == ["ok"]
