"""The rest of the system, as finance sees it. Each lookup runs with system rights, because finance staff may not
read these records themselves, and hands back only what an allocation or a budget needs."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import date

from django.db import connection
from django.db.models import Q

from apps.beneficiaries.domain.values import BeneficiaryStage, BeneficiaryStatus
from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.documents.services.subjects import SubjectScope
from apps.finance.domain.errors import ReceiptInUseError, RecipientNotEligibleError
from apps.finance.domain.fx import FUNCTIONAL_CURRENCY, FX_RATE_SCALE
from apps.finance.locks import Step, before_locking
from apps.finance.models import FinancialRecord
from apps.finance.ports import (
    EventGateway,
    EventSnapshot,
    RateSource,
    ReceiptStore,
    StudentChoice,
    StudentDirectory,
    StudentSnapshot,
)
from apps.identity.domain.roles import ScopeType
from apps.identity.models import ScopeNode
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.domain.money import Currency
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.subject_keys import refuse_if_erased

# Who an allocation may name: someone the programme supports at school or at college now.
_CAN_BE_NAMED = Q(
    stage__in=[BeneficiaryStage.SECONDARY.value, BeneficiaryStage.COLLEGE.value],
    status=BeneficiaryStatus.ACTIVE.value,
    archived_at__isnull=True,
    merged_into__isnull=True,
)
RECORD_SUBJECT = "financial_record"


class ScopeEventGateway:
    """Events as the registry of scopes knows them, which holds a name and nothing about their state."""

    def hold(self, event_id: uuid.UUID) -> EventSnapshot | None:
        assert_lock_rank(LockRank.SCOPE_NODE, "event")
        with rls_transaction(SYSTEM_CONTEXT):
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1 FROM identity_scopenode WHERE id = %s FOR SHARE", [event_id])
            return self.get_many([event_id]).get(event_id)

    def get_many(self, event_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, EventSnapshot]:
        with rls_transaction(SYSTEM_CONTEXT):
            events = ScopeNode.objects.filter(kind=ScopeType.EVENT.value, pk__in=set(event_ids))
            return {event.pk: EventSnapshot(event.pk, event.name) for event in events}


class BeneficiaryStudentDirectory:
    def hold(self, beneficiary_id: uuid.UUID) -> bool:
        before_locking(Step.STUDENT, [beneficiary_id])
        with rls_transaction(SYSTEM_CONTEXT):
            return Beneficiary.objects.select_for_update(no_key=True).filter(pk=beneficiary_id).first() is not None

    def require_eligible(self, beneficiary_id: uuid.UUID) -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            eligible = Beneficiary.objects.filter(_CAN_BE_NAMED, pk=beneficiary_id).exists()
        refuse_if_erased(SUBJECT_KIND, beneficiary_id)
        if not eligible:
            raise RecipientNotEligibleError()

    def search(self, text: str, *, by_name: bool, limit: int, not_of: uuid.UUID) -> Sequence[StudentChoice]:
        with rls_transaction(SYSTEM_CONTEXT):
            matches = Q(kh_code=text.upper())
            if by_name:
                matches |= Q(full_name__icontains=text)
            records = (
                Beneficiary.objects.filter(_CAN_BE_NAMED, matches)
                .exclude(user_id=not_of)
                .select_related("school")
                .order_by("full_name", "pk")
            )
            return [
                StudentChoice(record.pk, record.full_name, record.kh_code, record.school.name, record.stage)
                for record in records[:limit]
            ]

    def records_of(self, beneficiary_id: uuid.UUID) -> Collection[uuid.UUID]:
        with rls_transaction(SYSTEM_CONTEXT):
            merged_into = Beneficiary.objects.filter(pk=beneficiary_id).values_list("merged_into_id", flat=True).first()
            kept = merged_into or beneficiary_id
            return set(Beneficiary.objects.filter(Q(pk=kept) | Q(merged_into=kept)).values_list("pk", flat=True))

    def get_many(self, beneficiary_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, StudentSnapshot]:
        with rls_transaction(SYSTEM_CONTEXT):
            records = Beneficiary.objects.filter(pk__in=set(beneficiary_ids)).select_related("merged_into")
            return {record.pk: _snapshot(record, record.merged_into or record) for record in records}


def _snapshot(record: Beneficiary, kept: Beneficiary) -> StudentSnapshot:
    is_child = kept.stage == BeneficiaryStage.SECONDARY.value
    return StudentSnapshot(
        record.pk, record.full_name, record.kh_code, kept.school_id, is_child, merged_into_id=record.merged_into_id
    )


class DocumentReceiptStore:
    def attach(self, document_id: uuid.UUID, record_id: uuid.UUID, event_id: uuid.UUID) -> None:
        before_locking(Step.RECEIPT, [document_id])
        with rls_transaction(SYSTEM_CONTEXT):
            document = Document.objects.select_for_update().filter(pk=document_id).first()
            # Another event's file and a file of another kind read alike, so nobody learns that it exists.
            if (
                document is None
                or document.purpose != Purpose.RECEIPT.value
                or (document.scope_type, document.scope_id) != (ScopeType.EVENT.value, event_id)
            ):
                raise NotFoundError("Receipt not found on this event.")
            if document.status != Document.Status.AVAILABLE:
                raise ConflictError("This receipt has not passed its checks, so it cannot be attached yet.")
            if document.subject_type and (document.subject_type, document.subject_id) != (RECORD_SUBJECT, record_id):
                raise ReceiptInUseError()
            document.subject_type = RECORD_SUBJECT
            document.subject_id = record_id
            document.save(update_fields=["subject_type", "subject_id"])


def financial_record_scope(record_id: uuid.UUID) -> SubjectScope | None:
    with rls_transaction(SYSTEM_CONTEXT):
        event_id = FinancialRecord.objects.filter(pk=record_id).values_list("event_id", flat=True).first()
    return SubjectScope(ScopeType.EVENT, event_id) if event_id is not None else None


class FunctionalCurrencyOnly:
    """Knows the one rate that needs no source: a currency is worth itself."""

    def rate(self, currency: Currency, day: date) -> int | None:
        return FX_RATE_SCALE if currency == FUNCTIONAL_CURRENCY else None


class Gateways:
    """The adapters in use. An app that knows more about events replaces ``events`` from its own ready()."""

    events: EventGateway = ScopeEventGateway()
    students: StudentDirectory
    receipts: ReceiptStore = DocumentReceiptStore()
    rates: RateSource = FunctionalCurrencyOnly()


def register_event_gateway(gateway: EventGateway) -> EventGateway:
    """Install ``gateway`` and return the one it replaced."""
    previous, Gateways.events = Gateways.events, gateway
    return previous


def register_rate_source(source: RateSource) -> RateSource:
    """Install ``source`` and return the one it replaced."""
    previous, Gateways.rates = Gateways.rates, source
    return previous


def register_student_directory(directory: StudentDirectory) -> None:
    Gateways.students = directory
