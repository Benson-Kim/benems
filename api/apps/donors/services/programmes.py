"""What a donor can fund, and whom each such programme reaches. Everything here runs as the system."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from django.db.models import Q, QuerySet

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.joined_records import person_id
from apps.donors.domain.counties import county_label
from apps.donors.domain.values import ProgrammeKind
from apps.finance.domain.enums import AllocationStatus
from apps.finance.models import FundMovement, FundPool, MissionAllocation
from apps.missions.models import ProgrammeEvent
from apps.publications.domain.sources import Person
from apps.scholarships.domain.enums import AwardState
from apps.scholarships.models import ScholarshipAward, ScholarshipCycle

# Pairs of a programme's key and the key of someone it reaches.
Links = QuerySet[ScholarshipAward] | QuerySet[MissionAllocation] | QuerySet[FundMovement]


@dataclass(frozen=True, slots=True)
class _Programme:
    exists: Callable[[uuid.UUID], bool]
    links: Callable[[], Links]
    programme: str
    person: str


def _awards() -> Links:
    return ScholarshipAward.objects.exclude(state=AwardState.CANCELLED)


def _allocations() -> Links:
    return MissionAllocation.objects.filter(
        beneficiary__isnull=False,
        status__in=[AllocationStatus.APPROVED, AllocationStatus.DISBURSED],
        archived_at__isnull=True,
        withdrawn_by__isnull=True,
    )


def _payments() -> Links:
    return FundMovement.objects.filter(fund_pool__isnull=False, allocation__beneficiary__isnull=False)


_PROGRAMMES: Mapping[ProgrammeKind, _Programme] = {
    ProgrammeKind.SCHOLARSHIP_CYCLE: _Programme(
        lambda key: ScholarshipCycle.objects.filter(pk=key).exists(),
        _awards,
        "application__cycle_id",
        "application__beneficiary_id",
    ),
    ProgrammeKind.PROGRAMME_EVENT: _Programme(
        lambda key: ProgrammeEvent.objects.filter(pk=key).exists(), _allocations, "event_id", "beneficiary_id"
    ),
    ProgrammeKind.FUND_POOL: _Programme(
        lambda key: FundPool.objects.filter(pk=key).exists(), _payments, "fund_pool_id", "allocation__beneficiary_id"
    ),
}


def exists(kind: ProgrammeKind, programme_id: uuid.UUID) -> bool:
    return _PROGRAMMES[kind].exists(programme_id)


def people_in(kind: ProgrammeKind, programme_id: uuid.UUID) -> list[Person]:
    """Everyone the programme reaches, each once, however many records of them were merged."""
    programme = _PROGRAMMES[kind]
    linked = programme.links().filter(**{programme.programme: programme_id}).values(programme.person)
    kept = Beneficiary.objects.filter(
        Q(pk__in=linked, merged_into__isnull=True)
        | Q(pk__in=Beneficiary.objects.filter(pk__in=linked).values("merged_into"))
    )
    return [
        Person(person_id(key), (stage, county_label(county)))
        for key, stage, county in kept.order_by("pk").values_list("pk", "stage", "county")
    ]


def funding_of(beneficiary_ids: list[uuid.UUID]) -> Q:
    """The funded programmes that reach a person, as a condition on what donors fund."""
    reached = Q(pk__in=[])
    for kind, programme in _PROGRAMMES.items():
        links = programme.links().filter(**{f"{programme.person}__in": beneficiary_ids})
        reached |= Q(programme_kind=kind.value, programme_id__in=links.values(programme.programme))
    return reached
