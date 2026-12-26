"""Builders for committees and the people on them. Every name is invented."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.roles import Role, SafeguardingClearance, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode
from apps.identity.services import custody
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import GovernanceKind, Office
from apps.workspaces.domain.quorum import MotionCategory, Threshold, VoteChoice
from apps.workspaces.domain.sharing import ContactChannel, LinkKind, ResourceType
from apps.workspaces.models import CommitteeMembership, CommitteeMotion, CommitteeWorkspace, SchoolActivityWindow
from apps.workspaces.services import collaborations, committees, coordination, governance, memberships
from tests.conftest import appoint_to_safeguarding, grant
from tests.people import new_account, new_school

_numbers = itertools.count(1)


def current(person: AppUser) -> AppUser:
    """The account as it is once their access changed, which ends what they had open."""
    with rls_transaction(SYSTEM_CONTEXT):
        return AppUser.objects.get(pk=person.pk)


def administrator() -> AppUser:
    user = new_account("Access administrator")
    grant(user, Role.ACCESS_ADMINISTRATOR)
    return user


def custodians() -> tuple[AppUser, AppUser]:
    """Two people who have held their role long enough to appoint someone to safeguarding work. The second, who
    approves, is cleared for it."""
    pair = new_account("First custodian"), new_account("Second custodian")
    for person, is_cleared in zip(pair, (False, True), strict=True):
        settled(grant(person, Role.SYSTEM_ADMIN, has_safeguarding_grant=is_cleared))
    return pair


def settled(given: RoleGrant) -> RoleGrant:
    """As if it was given before the cooling period."""
    long_ago = timezone.now() - custody.COOLING_PERIOD - timedelta(days=1)
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(pk=given.pk).update(created_at=long_ago, valid_from=long_ago)
    return given


def committee(by: AppUser | None = None, **extra: Any) -> CommitteeWorkspace:
    number = next(_numbers)
    values: dict[str, Any] = {
        "code": f"C{number}",
        "slug": f"committee-{number}",
        "name": f"Committee {number}",
        "governance_kind": GovernanceKind.STANDING_COMMITTEE,
        **extra,
    }
    if values["governance_kind"] is GovernanceKind.WORKING_GROUP:
        values.setdefault("mandate_valid_until", timezone.now() + timedelta(days=60))
    return committees.create_workspace(by or administrator(), committees.WorkspaceDetails(**values), now=timezone.now())


def member(
    place: CommitteeWorkspace, office: Office = Office.MEMBER, by: AppUser | None = None, **extra: Any
) -> AppUser:
    person = new_account(f"{office.value} person")
    seat(person, place, office, by, **extra)
    return current(person)


def seat(
    person: AppUser, place: CommitteeWorkspace, office: Office = Office.MEMBER, by: AppUser | None = None, **extra: Any
) -> CommitteeMembership:
    return memberships.appoint(
        by or administrator(), place.pk, memberships.Appointment(person.pk, office, **extra), now=timezone.now()
    ).membership


def compartment_member(
    place: CommitteeWorkspace, pair: tuple[AppUser, AppUser], office: Office = Office.MEMBER
) -> AppUser:
    """Someone on a safeguarding committee, whom two custodians agreed to clear for it."""
    person = new_account(f"{office.value} person")
    with rls_transaction(SYSTEM_CONTEXT):
        scope = ScopeNode.objects.get(pk=place.pk)
    appoint_to_safeguarding(person, *pair, SafeguardingClearance.ADDED_CLEARANCE, scope)
    seat(person, place, office, pair[1])
    return current(person)


def motion(
    mover: AppUser,
    place: CommitteeWorkspace,
    category: MotionCategory = MotionCategory.GENERAL,
    threshold: Threshold = Threshold.SIMPLE,
) -> CommitteeMotion:
    return governance.move_motion(
        mover, place.pk, title="Adopt the plan", body="", category=category, threshold=threshold, now=timezone.now()
    ).motion


def vote(person: AppUser, item: CommitteeMotion, choice: VoteChoice = VoteChoice.FOR) -> governance.MotionView:
    return governance.cast_vote(person, item.workspace_id, item.pk, choice, now=timezone.now())


def close(person: AppUser, item: CommitteeMotion, version: int = 1, *, withdraw: bool = False) -> governance.MotionView:
    return governance.close_motion(
        person,
        item.workspace_id,
        item.pk,
        withdraw=withdraw,
        expected=ExpectedVersion(version),
        now=timezone.now(),
    )


def visit(person: AppUser, place: CommitteeWorkspace, school_id: uuid.UUID | None = None) -> SchoolActivityWindow:
    starts = timezone.now() + timedelta(days=3)
    return coordination.plan_window(
        person,
        place.pk,
        school_id or new_school().pk,
        title="Mentoring visit",
        note="Bring the forms",
        starts_at=starts,
        ends_at=starts + timedelta(hours=3),
        now=timezone.now(),
    )


def proposal(source: CommitteeWorkspace, target: CommitteeWorkspace, item: CommitteeMotion) -> Any:
    return collaborations.LinkProposal(
        source_committee_id=source.pk,
        target_code=target.code,
        link_type=LinkKind.RESOURCE,
        purpose="They plan the same visit",
        days=30,
        resource_type=ResourceType.COMMITTEE_MOTION,
        resource_id=item.pk,
    )


class Team:
    """A committee with a chair, a secretary and a member."""

    def __init__(self, place: CommitteeWorkspace | None = None) -> None:
        self.place = place or committee()
        by = administrator()
        self.chair = member(self.place, Office.CHAIR, by)
        self.secretary = member(self.place, Office.SECRETARY, by)
        self.member = member(self.place, Office.MEMBER, by)


def share(source: Team, target: Team, item: CommitteeMotion) -> collaborations.LinkView:
    now = timezone.now()
    link = collaborations.propose_link(source.member, proposal(source.place, target.place, item), now=now).link
    collaborations.approve_source(source.chair, link.pk, expected=ExpectedVersion(1), now=now)
    return collaborations.accept_target(target.chair, link.pk, expected=ExpectedVersion(2), now=now)


def contact(team: Team, *people: Beneficiary) -> int:
    """The team's member called them today."""
    return coordination.record_contacts(
        team.member,
        team.place.pk,
        [row.pk for row in people],
        channel=ContactChannel.CALL,
        contact_on=timezone.localdate(),
        now=timezone.now(),
    )


def refused_by_database(statement: Callable[[], object], words: str) -> None:
    with pytest.raises(DatabaseError, match=words), transaction.atomic():
        statement()


def committee_scope_of(place: CommitteeWorkspace) -> dict[str, Any]:
    return {"scope_type": ScopeType.COMMITTEE, "scope_id": place.pk, "scope_ref": place.name}
