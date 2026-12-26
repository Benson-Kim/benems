"""Academic results, one row per version of a term, and what staff know of a graduate's studies."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, TypedDict

from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.beneficiaries.domain.values import values_of
from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.about import not_future, record_child_change, trimmed
from apps.beneficiaries.services.access import lineage, lock_beneficiary, read_subject
from apps.beneficiaries.services.people import attach_accounts, usable_account
from apps.beneficiaries.services.sealed_text import reveal, seal_text
from apps.education.models import ACADEMIC_YEAR, AcademicPeriod, AcademicRecord, GraduateProfile
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.records import VersionGuard, breaks
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.schools.services.access import acting_as, whole_actor_may

_ORDER = Keyset("academic-records", ("-created_at", "-id"))
_VERSIONS = Keyset("academic-record-versions", ("-revision", "-id"))
NOT_FOUND = "Academic record not found."


@dataclass(frozen=True, slots=True)
class TermResults:
    level: str
    recorded_on: date | None = None
    subjects_recorded: int = 0
    average_grade: str = ""
    grade_label: str = ""
    grade_points: Decimal | None = None
    position: int | None = None
    total_in_class: int | None = None
    notes: str = ""


class GraduateChanges(TypedDict, total=False):
    kcse_year: int | None
    enrolments: list[dict[str, Any]]
    follow_up_reason: str
    follow_up_owner_id: uuid.UUID | None


def _rows_of(beneficiary: Beneficiary) -> QuerySet[AcademicRecord]:
    return AcademicRecord.objects.filter(beneficiary_id__in=lineage(beneficiary))


def _current_rows_of(beneficiary: Beneficiary) -> QuerySet[AcademicRecord]:
    return _rows_of(beneficiary).filter(superseded_by__isnull=True, is_withdrawn=False)


def list_academic_records(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[AcademicRecord]:
    """The current version of each term, without withdrawn ones."""
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.EDUCATION_VIEW, beneficiary_id, now or timezone.now())
        page = cursor_page(_current_rows_of(beneficiary), _ORDER, cursor=cursor, limit=limit)
        attach_accounts(page.items, "recorded_by")
        _reveal(page.items)
        return page


def _reveal(records: Iterable[AcademicRecord]) -> None:
    reveal(records, "notes", "change_reason")


def _find_record(beneficiary: Beneficiary, record_id: uuid.UUID) -> AcademicRecord:
    record = _rows_of(beneficiary).filter(pk=record_id).first()
    if record is None:
        raise NotFoundError(NOT_FOUND)
    return record


def get_academic_record(
    actor: AppUser, beneficiary_id: uuid.UUID, record_id: uuid.UUID, *, now: datetime | None = None
) -> AcademicRecord:
    """One version of a term, which may since have been corrected or withdrawn."""
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.EDUCATION_VIEW, beneficiary_id, now or timezone.now())
        record = _find_record(beneficiary, record_id)
        attach_accounts([record], "recorded_by")
        _reveal([record])
        return record


def list_revisions(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    record_id: uuid.UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[AcademicRecord]:
    """Every version of the term this record belongs to, newest first."""
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.EDUCATION_VIEW, beneficiary_id, now or timezone.now())
        record = _find_record(beneficiary, record_id)
        rows = AcademicRecord.objects.filter(
            beneficiary_id=record.beneficiary_id, academic_year=record.academic_year, term=record.term
        )
        page = cursor_page(rows, _VERSIONS, cursor=cursor, limit=limit)
        attach_accounts(page.items, "recorded_by")
        _reveal(page.items)
        return page


def _term(academic_year: str, term: str) -> tuple[str, str]:
    """One spelling of each term, so the same term cannot be recorded twice."""
    year = academic_year.strip()
    if not re.fullmatch(ACADEMIC_YEAR, year) or term not in values_of(AcademicPeriod):
        raise ValidationError("Give the year as 2026 or 2025/2026, and one of the listed terms.")
    return year, term


def _values(results: TermResults, now: datetime) -> dict[str, Any]:
    if results.position and results.total_in_class and results.position > results.total_in_class:
        raise ValidationError("The position cannot be higher than the number of students in the class.")
    values = trimmed(asdict(results))
    values["recorded_on"] = not_future(results.recorded_on, now, "record")
    return values


def add_academic_record(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    academic_year: str,
    term: str,
    results: TermResults,
    *,
    now: datetime | None = None,
) -> AcademicRecord:
    """Record a term. A term that was withdrawn starts again as its next version."""
    now = now or timezone.now()
    values = _values(results, now)
    year, term = _term(academic_year, term)
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_EDIT, beneficiary_id, now)
        beneficiary.require_active()
        heads = list(_rows_of(beneficiary).filter(academic_year=year, term=term, superseded_by__isnull=True))
        if any(not head.is_withdrawn for head in heads):
            raise ConflictError("Results for this term are already recorded. Correct that record instead.")
        withdrawn = next((head for head in heads if head.beneficiary_id == beneficiary.pk), None)
        record = AcademicRecord.objects.create(
            beneficiary=beneficiary,
            academic_year=year,
            term=term,
            supersedes=withdrawn,
            revision=withdrawn.revision + 1 if withdrawn else 1,
            change_reason=seal_text(beneficiary.pk, "Recorded again after being withdrawn." if withdrawn else ""),
            recorded_by=actor,
            created_at=now,
            **{**values, "notes": seal_text(beneficiary.pk, results.notes)},
        )
        _reveal([record])
        record_child_change("education.record.create", "academic_record", record, beneficiary, actor, decision)
    return record


def _supersede(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    record_id: uuid.UUID,
    expected: VersionGuard,
    reason: str,
    values: dict[str, Any] | None,
    now: datetime,
) -> AcademicRecord:
    """Append the next version of a term; no values means the term is withdrawn."""
    if not reason.strip():
        raise ValidationError("Give the reason for this change.")
    withdrawing = values is None
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_EDIT, beneficiary_id, now)
        beneficiary.require_active()
        current = _find_record(beneficiary, record_id)
        expected.check(current.revision)
        if current.is_withdrawn:
            raise ConflictError("This record was withdrawn.")
        about = current.beneficiary_id
        if values is None:
            # Its notes are copied still sealed, which works because the new row is about the same record.
            values = {name: getattr(current, name) for name in TermResults.__dataclass_fields__}
        else:
            values = {**values, "notes": seal_text(about, values["notes"])}
        try:
            with transaction.atomic():
                record = AcademicRecord.objects.create(
                    # A term inherited from a merged duplicate keeps its chain there.
                    beneficiary_id=about,
                    academic_year=current.academic_year,
                    term=current.term,
                    supersedes=current,
                    revision=current.revision + 1,
                    is_withdrawn=withdrawing,
                    change_reason=seal_text(about, reason),
                    recorded_by=actor,
                    created_at=now,
                    **values,
                )
        except IntegrityError as error:
            if not breaks(error, "supersedes_id"):
                raise
            raise ConflictError("This record has a newer version. Reload it before changing it.") from None
        _reveal([record])
        action = "education.record.withdraw" if withdrawing else "education.record.correct"
        record_child_change(action, "academic_record", record, beneficiary, actor, decision, supersedes=str(current.pk))
    return record


def correct_academic_record(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    record_id: uuid.UUID,
    expected: VersionGuard,
    results: TermResults,
    reason: str,
    *,
    now: datetime | None = None,
) -> AcademicRecord:
    now = now or timezone.now()
    return _supersede(actor, beneficiary_id, record_id, expected, reason, _values(results, now), now)


def withdraw_academic_record(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    record_id: uuid.UUID,
    expected: VersionGuard,
    reason: str,
    *,
    now: datetime | None = None,
) -> AcademicRecord:
    return _supersede(actor, beneficiary_id, record_id, expected, reason, None, now or timezone.now())


def require_no_shared_term(source: Beneficiary, target: Beneficiary) -> None:
    """One result counts for each term, and only someone who knows the school's report can say which."""
    kept, offered = (_current_rows_of(item).values_list("academic_year", "term") for item in (target, source))
    shared = sorted(set(kept) & set(offered))
    if shared:
        year, term = shared[0]
        raise ConflictError(f"Both records have results for {term} {year}. Withdraw one of them before merging.")


def get_graduate_profile(actor: AppUser, beneficiary_id: uuid.UUID, *, now: datetime | None = None) -> GraduateProfile:
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.EDUCATION_VIEW, beneficiary_id, now or timezone.now())
        profile = GraduateProfile.objects.filter(beneficiary=beneficiary).first()
        if profile is None:
            raise NotFoundError("No graduate profile has been recorded.")
        return profile


def save_graduate_profile(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    expected: VersionGuard | None,
    changes: GraduateChanges,
    *,
    now: datetime | None = None,
) -> GraduateProfile:
    """Create the profile (no expected version) or change the given fields of the one already there."""
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_EDIT, beneficiary_id, now)
        beneficiary.require_active()
        values = trimmed(changes)
        owner_id = changes.get("follow_up_owner_id")
        if owner_id is not None:
            _require_follow_up_owner(owner_id, beneficiary, now)
        profile = GraduateProfile.objects.filter(beneficiary=beneficiary).first()
        if profile is None:
            if expected is not None:
                raise NotFoundError("No graduate profile has been recorded.")
            profile = GraduateProfile.objects.create(
                beneficiary=beneficiary, updated_by=actor, created_at=now, updated_at=now, **values
            )
            record_child_change("education.graduate.create", "graduate_profile", profile, beneficiary, actor, decision)
            return profile
        if expected is None:
            raise ConflictError("This beneficiary already has a graduate profile. Change that one instead.")
        expected.check(profile.version)
        changed = profile.apply(values)
        if changed:
            profile.updated_by = actor
            profile.save_revision((*changed, "updated_by"), now)
            record_child_change(
                "education.graduate.update",
                "graduate_profile",
                profile,
                beneficiary,
                actor,
                decision,
                fields=list(changed),
            )
        else:
            guard_sensitive_read(actor_id=actor.pk, resource_type="graduate_profile", record_ids=[profile.pk])
    return profile


def _require_follow_up_owner(owner_id: uuid.UUID, beneficiary: Beneficiary, now: datetime) -> None:
    owner = usable_account(owner_id)
    if owner is None or not whole_actor_may(owner, Action.BENEFICIARY_VIEW, beneficiary.school_id, now):
        raise ValidationError("Choose a staff member who can see this beneficiary.")
