"""Finds graduates among the beneficiaries: a graduate's id here is the id of their beneficiary record.

Beneficiaries open only to the staff of their school, so each lookup runs in its own system block and returns
snapshots. Enrollments are not recorded yet, so this directory knows none.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping

from django.db.models import Q
from django.db.models.functions import Coalesce

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.access import own_record_ids
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.domain.ports import EnrollmentSnapshot, GraduateDirectoryPort, GraduateSnapshot, PersonRecords
from apps.schools.domain.codes import normalize_code


def _snapshot(record: Beneficiary) -> GraduateSnapshot:
    kept = record.merged_into or record
    return GraduateSnapshot(
        graduate_id=record.pk,
        display_name=record.full_name,
        is_active=kept.archived_at is None,
        is_merged=record.merged_into_id is not None,
    )


class BeneficiaryDirectory:
    def hold(self, graduate_id: uuid.UUID) -> GraduateSnapshot | None:
        with rls_transaction(SYSTEM_CONTEXT):
            Beneficiary.objects.select_for_update(no_key=True).filter(pk=graduate_id).first()
        return self.get(graduate_id)

    def get(self, graduate_id: uuid.UUID) -> GraduateSnapshot | None:
        return self.get_many([graduate_id]).get(graduate_id)

    def get_many(self, graduate_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, GraduateSnapshot]:
        wanted = set(graduate_ids)
        if not wanted:
            return {}
        with rls_transaction(SYSTEM_CONTEXT):
            records = Beneficiary.objects.select_related("merged_into").filter(pk__in=wanted)
            return {record.pk: _snapshot(record) for record in records}

    def search(self, text: str, limit: int) -> frozenset[uuid.UUID]:
        with rls_transaction(SYSTEM_CONTEXT):
            records = Beneficiary.objects.filter(Q(full_name__icontains=text) | Q(kh_code__icontains=text))
            return frozenset(records.order_by("full_name", "pk").values_list("pk", flat=True)[:limit])

    def person(self, graduate_id: uuid.UUID) -> PersonRecords:
        with rls_transaction(SYSTEM_CONTEXT):
            merged_into = Beneficiary.objects.filter(pk=graduate_id).values_list("merged_into_id", flat=True).first()
            kept = merged_into or graduate_id
            records = Beneficiary.objects.filter(Q(pk=kept) | Q(merged_into=kept)).values_list("pk", "user_id")
            return PersonRecords(
                record_ids=frozenset({graduate_id, *(pk for pk, _ in records)}),
                account_ids=frozenset(user_id for _, user_id in records if user_id is not None),
            )

    def count_people(self, graduate_ids: Iterable[uuid.UUID]) -> int:
        wanted = set(graduate_ids)
        with rls_transaction(SYSTEM_CONTEXT):
            kept = Beneficiary.objects.filter(pk__in=wanted).values(kept=Coalesce("merged_into_id", "id"))
            return kept.distinct().count()

    def records_of(self, account_id: uuid.UUID) -> frozenset[uuid.UUID]:
        return own_record_ids(account_id)

    def get_enrollment(self, enrollment_id: uuid.UUID) -> EnrollmentSnapshot | None:
        return None


def graduate_scope(code: str) -> tuple[uuid.UUID, str] | None:
    """The record a graduate's access takes its id from, and the code it goes by, for the scope registry."""
    with rls_transaction(SYSTEM_CONTEXT):
        return (
            Beneficiary.objects.filter(kh_code=normalize_code(code), archived_at__isnull=True)
            .values_list("pk", "kh_code")
            .first()
        )


_directory: GraduateDirectoryPort | None = None


def register_graduate_directory(directory: GraduateDirectoryPort) -> GraduateDirectoryPort | None:
    """Install ``directory`` and return the one it replaced."""
    global _directory
    previous, _directory = _directory, directory
    return previous


def graduate_directory() -> GraduateDirectoryPort:
    if _directory is None:
        raise RuntimeError("No graduate directory is registered.")
    return _directory
