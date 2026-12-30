"""Operations packs: a copy of the plan that one person takes along, for a day at most."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Any

from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.domain.roles import SensitivityTier
from apps.identity.models import AppUser
from apps.missions.domain.enums import (
    AssignmentStatus,
    EventPhase,
    EventType,
    LogisticsState,
    RetreatDayState,
    SessionState,
)
from apps.missions.domain.errors import PackUnavailableError
from apps.missions.domain.pack import PackRow
from apps.missions.domain.rules import ORGANIZATION_TIME_ZONE, PACK_LIFETIME
from apps.missions.models import (
    LogisticsItem,
    OperationsPackTicket,
    ProgrammeEvent,
    RetreatDay,
    RetreatSession,
    SchoolCohortDayCount,
    VolunteerAssignment,
)
from apps.missions.selectors.visibility import own_packs
from apps.missions.services.context import (
    PACK,
    Caller,
    acting,
    await_erasure,
    before_locking_records,
    event_target,
    finish,
    hold_caller,
    names_of,
)
from apps.missions.services.events import find_mission
from apps.missions.services.plan import hold_programme
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.models import School
from apps.teams.models import TeamMember

_PURGE_BATCH = 200


def _authorize(caller: Caller, mission: ProgrammeEvent) -> PolicyDecision:
    return caller.authorize(
        Action.MISSION_EXPORT_PACK,
        event_target(mission),
        sensitivity=SensitivityTier.RESTRICTED,
        with_children=True,
    )


def _words(code: str) -> str:
    return code.replace("_", " ").capitalize()


def _text(value: object) -> str:
    return "" if value is None else str(value)


def _snapshot(root: ProgrammeEvent) -> dict[str, Any]:
    """Needs system rights. ``people`` names whoever the rows mention, so erasing one of them finds this pack."""
    children = list(
        ProgrammeEvent.objects.filter(parent_event=root, archived_at__isnull=True)
        .exclude(phase=EventPhase.CANCELLED.value)
        .select_related("visit")
        .order_by("starts_on", "pk")
    )
    parts = [root, *children]
    days = list(RetreatDay.objects.filter(retreat__in=children).order_by("day_number"))
    # Cancelling a day leaves its sessions and expected pupils as they were, for when it is planned again.
    going = [day for day in days if day.state != RetreatDayState.CANCELLED]
    sessions = list(
        RetreatSession.objects.filter(day__in=going, state=SessionState.PLANNED.value)
        .select_related("day")
        .order_by("day__day_number", "start_time", "pk")
    )
    counts = list(
        SchoolCohortDayCount.objects.filter(day__in=going).select_related("day").order_by("day__day_number", "pk")
    )
    items = list(
        LogisticsItem.objects.filter(event__in=parts)
        .exclude(state=LogisticsState.CANCELLED.value)
        .order_by("category", "label", "pk")
    )
    bookings = list(
        VolunteerAssignment.objects.filter(event__in=parts, status=AssignmentStatus.CONFIRMED.value)
        .select_related("event", "session")
        .order_by("starts_at", "pk")
    )
    member_ids = {
        *(one.owner_id for one in parts),
        *(one.owner_id for one in sessions),
        *(one.custodian_id for one in counts),
        *(one.responsible_id for one in items),
        *(one.member_id for one in bookings),
    } - {None}
    people = names_of(member_ids, TeamMember)
    schools = names_of(
        [*(one.school_id for one in counts), *(one.visit.school_id for one in children if _is_visit(one))], School
    )

    def person(member_id: uuid.UUID | None) -> str:
        return people.get(member_id, "") if member_id else ""

    rows = [
        PackRow(
            section=_words(one.type),
            item=schools.get(one.visit.school_id, one.title) if _is_visit(one) else one.title,
            date=" to ".join(sorted({day.isoformat() for day in (one.starts_on, one.ends_on) if day})),
            start=_text(one.local_time),
            place=one.venue,
            person=person(one.owner_id),
            quantity=_text(one.visit.planned_count) if _is_visit(one) else "",
            state=_words(one.visit.confirmation if _is_visit(one) else one.phase),
        )
        for one in parts
    ]
    rows += [
        PackRow(
            "Retreat day",
            f"Day {day.day_number}",
            date=_text(day.local_date),
            place=day.venue,
            state=_words(day.state),
        )
        for day in days
    ]
    rows += [
        PackRow(
            section="Session",
            item=session.title,
            date=_text(session.day.local_date),
            start=_text(session.start_time),
            end=_text(session.end_time),
            place=session.day.venue,
            person=person(session.owner_id),
        )
        for session in sessions
    ]
    rows += [
        PackRow(
            section="Expected pupils",
            item=schools.get(count.school_id, ""),
            date=_text(count.day.local_date),
            person=person(count.custodian_id),
            quantity=_text(count.planned_count),
        )
        for count in counts
    ]
    rows += [
        PackRow(
            section="Volunteer",
            item=booking.session.title if booking.session else booking.event.title,
            date=booking.starts_at.astimezone(ORGANIZATION_TIME_ZONE).date().isoformat(),
            start=f"{booking.starts_at.astimezone(ORGANIZATION_TIME_ZONE):%H:%M}",
            end=f"{booking.ends_at.astimezone(ORGANIZATION_TIME_ZONE):%H:%M}",
            person=person(booking.member_id),
            state=_words(booking.role),
        )
        for booking in bookings
    ]
    rows += [
        PackRow(
            section="Logistics",
            item=item.label,
            person=person(item.responsible_id),
            quantity=" ".join(part for part in (_text(item.required_quantity), item.unit) if part),
            state=_words(item.state),
        )
        for item in items
    ]
    return {"rows": [asdict(row) for row in rows], "people": sorted(str(one) for one in member_ids)}


def _is_visit(event: ProgrammeEvent) -> bool:
    return event.type == EventType.SCHOOL_VISIT


def prepare_pack(user: AppUser, mission_id: uuid.UUID, purpose: str, *, now: datetime) -> OperationsPackTicket:
    with acting(user, now) as caller:
        seen = find_mission(caller, mission_id)
        decision = _authorize(caller, seen)
        with caller.elevated():
            named = frozenset(_snapshot(seen)["people"])
        await_erasure(uuid.UUID(one) for one in named)
        hold_caller(caller)
        held = hold_programme(caller, seen)
        held.root.require_active()
        with caller.elevated():
            snapshot = _snapshot(held.root)
            if not named.issuperset(snapshot["people"]):
                raise ConflictError("The plan changed while the pack was being prepared. Try again.")
            pack = OperationsPackTicket.objects.create(
                event=held.root,
                requested_by=user,
                purpose=purpose,
                programme_revision=held.root.programme_revision,
                snapshot_json=snapshot,
                created_at=now,
                expires_at=now + PACK_LIFETIME,
            )
        finish(caller, decision, "mission.pack.prepare", PACK, pack.pk, _about(pack))
        return pack


def _about(pack: OperationsPackTicket) -> dict[str, Any]:
    return {"event_id": str(pack.event_id), "revision": pack.programme_revision}


def _hold_own(caller: Caller, mission_id: uuid.UUID, ticket_id: uuid.UUID) -> OperationsPackTicket:
    """Someone else's pack looks the same as one that does not exist."""
    seen = own_packs(caller).filter(event_id=mission_id, pk=ticket_id).first()
    if seen is None:
        raise NotFoundError("Operations pack not found.")
    with caller.elevated():
        before_locking_records("operations pack")
        return OperationsPackTicket.objects.select_for_update().get(pk=seen.pk)


def open_pack(
    user: AppUser, mission_id: uuid.UUID, ticket_id: uuid.UUID, *, now: datetime
) -> tuple[str, list[PackRow]]:
    """The trip's code and the pack's rows, for a download that is recorded."""
    with acting(user, now) as caller:
        mission = find_mission(caller, mission_id)
        decision = _authorize(caller, mission)
        hold_caller(caller)
        pack = _hold_own(caller, mission_id, ticket_id)
        if not pack.is_open(now):
            raise PackUnavailableError()
        pack.download_count += 1
        with caller.elevated():
            pack.save(update_fields=["download_count"])
            code = ProgrammeEvent.objects.select_related("trip").get(pk=mission.pk).trip.occurrence_code
        rows = [PackRow(**row) for row in pack.snapshot_json["rows"]]
        finish(caller, decision, "mission.pack.download", PACK, pack.pk, {**_about(pack), "rows": len(rows)})
        return code, rows


def withdraw_pack(user: AppUser, mission_id: uuid.UUID, ticket_id: uuid.UUID, *, now: datetime) -> OperationsPackTicket:
    """Withdrawing one's own pack only takes something away, so it needs no fresh proof of who is asking."""
    with acting(user, now) as caller:
        decision = _authorize(caller, find_mission(caller, mission_id))
        hold_caller(caller)
        pack = _hold_own(caller, mission_id, ticket_id)
        if pack.revoked_at is None:
            with caller.elevated():
                _empty(pack, now)
        finish(caller, decision, "mission.pack.withdraw", PACK, pack.pk, _about(pack))
        return pack


def _empty(pack: OperationsPackTicket, now: datetime) -> None:
    pack.revoked_at = now
    pack.snapshot_json = {}
    pack.save(update_fields=["revoked_at", "snapshot_json"])


def empty_expired_packs(*, now: datetime) -> int:
    """An expired pack can no longer be downloaded; this removes what it held."""
    with rls_transaction(SYSTEM_CONTEXT):
        before_locking_records("operations packs")
        due = OperationsPackTicket.objects.select_for_update(skip_locked=True).filter(
            revoked_at__isnull=True, expires_at__lte=now
        )
        expired = list(due.order_by("expires_at", "pk")[:_PURGE_BATCH])
        for pack in expired:
            _empty(pack, now)
    return len(expired)
