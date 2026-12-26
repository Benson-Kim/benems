"""The calendar and contact counts that committees share without showing each other why.

Another committee's visit is only a time the school is busy. Contacts with beneficiaries come back as counts for a
whole group. A safeguarding committee writes to neither, so nothing here can hint that a case is open.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from django.db import connection

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.access import hold_beneficiaries
from apps.identity.domain.policy import Action, has_role_for
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.records import VersionGuard
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.schools.models import School
from apps.schools.services.schools import hold_active_school
from apps.workspaces.domain.sharing import (
    CONTACT_COOLDOWN_DAYS,
    MAX_LOAD_CHECK,
    MIN_LOAD_CHECK,
    AccessMode,
    ContactChannel,
    ResourceType,
    WindowState,
)
from apps.workspaces.models import BeneficiaryContactLoad, CommitteeWorkspace, SchoolActivityWindow
from apps.workspaces.services.locks import (
    CONTACT,
    WINDOW,
    Caller,
    hold_working,
    hold_workspaces,
    lock_record,
    reading,
    writing,
)

MAX_CHOICES = 50
MAX_RANGE = timedelta(days=366)
WINDOW_LABEL = "School visit window"
TOO_FEW = f"Ask about at least {MIN_LOAD_CHECK} beneficiaries, so that the answer is never about one person."
NO_CALENDAR = "This committee does not use the shared calendar."


@dataclass(frozen=True, slots=True)
class BusySlot:
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True, slots=True)
class SchoolCalendar:
    own: list[SchoolActivityWindow]
    busy: list[BusySlot]


@dataclass(frozen=True, slots=True)
class SchoolChoices:
    found: list[tuple[uuid.UUID, str]]
    has_more: bool


@dataclass(frozen=True, slots=True)
class ContactCheck:
    total_checked: int
    in_cooldown_count: int
    next_clear_date: date | None


def _require_role(caller: Caller, action: Action) -> None:
    if not has_role_for(load_actor(caller.user), action, caller.now):
        raise PermissionDeniedError("You cannot open the shared calendar.")


def _merged(slots: Sequence[BusySlot]) -> list[BusySlot]:
    """Overlapping visits as one slot, so that nobody can count the committees behind it."""
    merged: list[BusySlot] = []
    for slot in sorted(slots, key=lambda item: item.starts_at):
        if merged and slot.starts_at <= merged[-1].ends_at:
            merged[-1] = BusySlot(merged[-1].starts_at, max(merged[-1].ends_at, slot.ends_at))
        else:
            merged.append(slot)
    return merged


def find_schools(user: AppUser, search: str, *, now: datetime) -> SchoolChoices:
    """Names only: whoever plans a visit chooses among all schools, also those whose own page they may not open."""
    with reading(user, now) as caller:
        _require_role(caller, Action.COORDINATION_VIEW)
        with caller.elevated():
            schools = School.objects.filter(archived_at__isnull=True, name__icontains=search.strip())
            found = list(schools.order_by("name", "id").values_list("id", "name")[: MAX_CHOICES + 1])
    return SchoolChoices(found[:MAX_CHOICES], len(found) > MAX_CHOICES)


def school_calendar(
    user: AppUser, school_id: uuid.UUID, *, starts_at: datetime, ends_at: datetime, now: datetime
) -> SchoolCalendar:
    if not timedelta(0) < ends_at - starts_at <= MAX_RANGE:
        raise ValidationError("Choose a period of up to a year.")
    with reading(user, now) as caller:
        _require_role(caller, Action.COORDINATION_VIEW)
        in_range = SchoolActivityWindow.objects.filter(school=school_id, starts_at__lt=ends_at, ends_at__gt=starts_at)
        opened = caller.reach.records(ResourceType.SCHOOL_ACTIVITY_WINDOW, now)
        own = list(in_range.filter(opened).order_by("starts_at", "id"))
        with caller.elevated():
            others = in_range.exclude(state=WindowState.CANCELLED.value).exclude(pk__in=[row.pk for row in own])
            busy = [BusySlot(*times) for times in others.values_list("starts_at", "ends_at")]
        caller.disclose(WINDOW, [row.pk for row in own])
        return SchoolCalendar(own, _merged(busy))


def get_window(user: AppUser, window_id: uuid.UUID, *, now: datetime) -> SchoolActivityWindow:
    with reading(user, now) as caller:
        window = _find_window(caller, window_id)
        caller.disclose(WINDOW, [window.pk])
        return window


def _find_window(caller: Caller, window_id: uuid.UUID) -> SchoolActivityWindow:
    opened = caller.reach.records(ResourceType.SCHOOL_ACTIVITY_WINDOW, caller.now)
    window = SchoolActivityWindow.objects.filter(opened, pk=window_id).first()
    if window is None:
        raise NotFoundError(f"{WINDOW_LABEL} not found.")
    return window


def _require_calendar(workspace: CommitteeWorkspace) -> None:
    if workspace.is_safeguarding_compartment:
        raise ConflictError(NO_CALENDAR)


def plan_window(
    user: AppUser,
    workspace_id: uuid.UUID,
    school_id: uuid.UUID,
    *,
    title: str,
    note: str,
    starts_at: datetime,
    ends_at: datetime,
    now: datetime,
) -> SchoolActivityWindow:
    """Committees may plan over each other: the calendar shows the school is busy and people decide."""
    _require_order(starts_at, ends_at)
    with writing(user, now) as caller:
        caller.own_workspace(workspace_id)
        workspace = hold_working(caller, workspace_id)
        decision = caller.authorize(Action.COORDINATION_PLAN, workspace)
        caller.seat(workspace)
        _require_calendar(workspace)
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "school")
        with caller.elevated():
            window = SchoolActivityWindow.objects.create(
                workspace=workspace,
                school=hold_active_school(school_id),
                title=title.strip(),
                note=note.strip(),
                starts_at=starts_at,
                ends_at=ends_at,
                created_by=caller.user,
                created_at=now,
                updated_at=now,
            )
        caller.finish(decision, "workspace.window.create", WINDOW, window.pk, workspace, {"school_id": str(school_id)})
        return window


def _require_order(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise ValidationError("A visit ends after it starts.")


def _guest_may_change(caller: Caller, window: SchoolActivityWindow) -> bool:
    with caller.elevated():
        pins = caller.reach.pins(ResourceType.SCHOOL_ACTIVITY_WINDOW, caller.now)
        return pins.filter(resource_id=window.pk, access_mode=AccessMode.WRITE.value).exists()


def change_window(
    user: AppUser, window_id: uuid.UUID, changes: Mapping[str, Any], *, expected: VersionGuard, now: datetime
) -> SchoolActivityWindow:
    """``changes`` holds only the fields to change: title, note, starts_at, ends_at and state."""
    with writing(user, now) as caller:
        found = _find_window(caller, window_id)
        workspace = hold_workspaces(caller, found.workspace_id)[found.workspace_id]
        if caller.reach.is_guest and _guest_may_change(caller, found):
            decision = caller.authorize_guest(Action.COORDINATION_PLAN)
        else:
            decision = caller.authorize(Action.COORDINATION_PLAN, workspace)
            caller.seat(workspace)
        workspace.require_active()
        with caller.elevated():
            window = lock_record(SchoolActivityWindow.objects.all(), window_id, WINDOW_LABEL)
            expected.check(window.version)
            if window.state == WindowState.CANCELLED:
                raise ConflictError("This visit was cancelled. Plan a new one.")
            changed = window.apply(changes)
            _require_order(window.starts_at, window.ends_at)
            if changed:
                window.save_revision(changed, now)
        caller.finish(decision, "workspace.window.update", WINDOW, window.pk, workspace, {"fields": sorted(changed)})
        return window


def record_contacts(
    user: AppUser,
    workspace_id: uuid.UUID,
    beneficiary_ids: Sequence[uuid.UUID],
    *,
    channel: ContactChannel,
    contact_on: date,
    now: datetime,
) -> int:
    wanted = _distinct(beneficiary_ids)
    with writing(user, now) as caller:
        caller.own_workspace(workspace_id)
        workspace = hold_working(caller, workspace_id)
        decision = caller.authorize(Action.COORDINATION_PLAN, workspace)
        caller.seat(workspace)
        _require_calendar(workspace)
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, CONTACT)
        with caller.elevated():
            kept = _kept_records(wanted)
            people = hold_beneficiaries(*kept.values())
            # An erased record is archived too. One merged since it was looked up is refused rather than named.
            if len(kept) != len(wanted) or any(row.archived_at is not None for row in people):
                raise NotFoundError("One of these beneficiaries was not found.")
            made = BeneficiaryContactLoad.objects.bulk_create(
                BeneficiaryContactLoad(
                    workspace=workspace,
                    beneficiary=person,
                    channel=channel.value,
                    contact_on=contact_on,
                    recorded_by=caller.user,
                    created_at=now,
                )
                for person in people
            )
        caller.finish(decision, "workspace.contact.record", CONTACT, workspace.pk, workspace, {"count": len(made)})
        return len(made)


def _kept_records(wanted: Sequence[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """Each id that exists, with the record that stands for that person after any merge."""
    rows = Beneficiary.objects.filter(pk__in=wanted).values_list("pk", "merged_into")
    return {row_id: merged or row_id for row_id, merged in rows}


def _distinct(ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    wanted = sorted(set(ids))
    if not 1 <= len(wanted) <= MAX_LOAD_CHECK:
        raise ValidationError(f"Name between 1 and {MAX_LOAD_CHECK} beneficiaries.")
    return wanted


def check_contacts(
    user: AppUser, beneficiary_ids: Sequence[uuid.UUID], proposed_on: date, *, now: datetime
) -> ContactCheck:
    """How many of a group were contacted lately, by any committee, and when the whole group is clear."""
    wanted = _distinct(beneficiary_ids)
    with reading(user, now) as caller:
        if not caller.reach.committee_ids or not has_role_for(
            load_actor(caller.user), Action.COORDINATION_PLAN, caller.now
        ):
            raise PermissionDeniedError("Only members of a committee can plan contacts.")
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT * FROM app_check_beneficiary_load(%s, %s)", [wanted, proposed_on])
                counted = cursor.fetchone()
                found = ContactCheck(*counted) if counted else None
        else:
            with caller.elevated():
                found = _count_contacts(wanted, proposed_on)
        if found is None:
            raise ValidationError(TOO_FEW)
        return found


def _count_contacts(wanted: Sequence[uuid.UUID], proposed_on: date) -> ContactCheck | None:
    """The same count for an engine without the lookup."""
    cooldown = timedelta(days=CONTACT_COOLDOWN_DAYS)
    kept = _kept_records(wanted)
    if Beneficiary.objects.filter(pk__in=kept.values(), archived_at__isnull=True).count() < MIN_LOAD_CHECK:
        return None
    recent = dict(
        BeneficiaryContactLoad.objects.filter(
            beneficiary__in=kept.values(), contact_on__gt=proposed_on - cooldown, contact_on__lt=proposed_on + cooldown
        )
        .order_by("contact_on")
        .values_list("beneficiary", "contact_on")
    )
    dates = [recent[person] for person in kept.values() if person in recent]
    return ContactCheck(len(wanted), len(dates), max(dates) + cooldown if dates else None)
