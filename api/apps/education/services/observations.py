"""What staff observed about a beneficiary. The beneficiary's own account can never read these."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from django.utils import timezone

from apps.beneficiaries.domain.values import OBSERVATION_READERS, ObservationAudience, ObservationTone
from apps.beneficiaries.models import Beneficiary, BeneficiaryObservation
from apps.beneficiaries.services.about import (
    not_future,
    readable_by,
    record_child_change,
    require_author_or_steward,
)
from apps.beneficiaries.services.access import lineage, lock_beneficiary, read_subject
from apps.beneficiaries.services.people import attach_accounts
from apps.education.models import AcademicRecord
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.records import VersionGuard
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.schools.services.access import acting_as

_ORDER = Keyset("observations", ("-created_at", "-id"))


@dataclass(frozen=True, slots=True)
class ObservationDetails:
    tone: ObservationTone
    title: str
    audience: ObservationAudience
    description: str = ""
    category: str = ""
    subject: str = ""
    observed_on: date | None = None
    academic_record_id: uuid.UUID | None = None


def _name_terms(rows: Iterable[BeneficiaryObservation]) -> None:
    """Correcting a term gives it a new id, so a reader matches an observation to its term by year and term."""
    linked = [(row, row.academic_record_id) for row in rows if row.academic_record_id]
    records = AcademicRecord.objects.filter(pk__in={record_id for _, record_id in linked})
    terms = {pk: (year, term) for pk, year, term in records.values_list("pk", "academic_year", "term")}
    for row, record_id in linked:
        row.observed_term = terms.get(record_id)


def _is_a_term_of(beneficiary: Beneficiary, record_id: uuid.UUID) -> bool:
    return AcademicRecord.objects.filter(pk=record_id, beneficiary_id__in=lineage(beneficiary)).exists()


def list_observations(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[BeneficiaryObservation]:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.EDUCATION_VIEW, beneficiary_id, now)
        rows = beneficiary.observations.filter(
            readable_by(actor, beneficiary, OBSERVATION_READERS, now), archived_at__isnull=True
        )
        page = cursor_page(rows, _ORDER, cursor=cursor, limit=limit)
        attach_accounts(page.items, "author")
        _name_terms(page.items)
        return page


def _readable(
    actor: AppUser, beneficiary: Beneficiary, observation_id: uuid.UUID, now: datetime
) -> BeneficiaryObservation:
    observation = beneficiary.observations.filter(
        readable_by(actor, beneficiary, OBSERVATION_READERS, now), pk=observation_id
    ).first()
    if observation is None:
        raise NotFoundError("Observation not found.")
    attach_accounts([observation], "author")
    _name_terms([observation])
    return observation


def get_observation(
    actor: AppUser, beneficiary_id: uuid.UUID, observation_id: uuid.UUID, *, now: datetime | None = None
) -> BeneficiaryObservation:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.EDUCATION_VIEW, beneficiary_id, now)
        return _readable(actor, beneficiary, observation_id, now)


def add_observation(
    actor: AppUser, beneficiary_id: uuid.UUID, details: ObservationDetails, *, now: datetime | None = None
) -> BeneficiaryObservation:
    now = now or timezone.now()
    observed_on = not_future(details.observed_on, now, "observation")
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.EDUCATION_RECORD, beneficiary_id, now)
        beneficiary.require_active()
        if details.academic_record_id and not _is_a_term_of(beneficiary, details.academic_record_id):
            raise ValidationError("Choose one of this beneficiary's academic records.")
        observation = BeneficiaryObservation.objects.create(
            beneficiary=beneficiary,
            academic_record_id=details.academic_record_id,
            tone=details.tone.value,
            title=details.title.strip(),
            description=details.description.strip(),
            category=details.category.strip(),
            subject=details.subject.strip(),
            audience=details.audience.value,
            observed_on=observed_on,
            author=actor,
            created_at=now,
            updated_at=now,
        )
        _name_terms([observation])
        record_child_change("beneficiary.observation.create", "observation", observation, beneficiary, actor, decision)
    return observation


def archive_observation(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    observation_id: uuid.UUID,
    expected: VersionGuard,
    reason: str,
    *,
    now: datetime | None = None,
) -> BeneficiaryObservation:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.EDUCATION_RECORD, beneficiary_id, now)
        beneficiary.require_active()
        observation = _readable(actor, beneficiary, observation_id, now)
        require_author_or_steward(actor, observation, beneficiary, now)
        expected.check(observation.version)
        observation.archive(actor, reason, now)
        record_child_change("beneficiary.observation.archive", "observation", observation, beneficiary, actor, decision)
    return observation
