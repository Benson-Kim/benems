from __future__ import annotations

from django.db.models import QuerySet

from apps.platform.services.personal_data import ANY_KIND, ERASED_TEXT, PersonalData, Subject, registry
from apps.retention.models import AccountRelease, ErasureRequest, LegalHold

_CODES = "Holds codes and identifiers only"


def _holds(subject: Subject) -> QuerySet[LegalHold]:
    return LegalHold.objects.filter(subject_kind=subject.kind, subject_id=subject.subject_id)


def _erasures(subject: Subject) -> QuerySet[ErasureRequest]:
    return ErasureRequest.objects.filter(subject_kind=subject.kind, subject_id=subject.subject_id)


registry.declare(
    PersonalData(
        "retention.SubjectKey",
        keep={"subject_kind": _CODES, "sealed_key": "Destroyed as the last step of the erasure itself"},
    ),
    PersonalData(
        "retention.LegalHold",
        rows={ANY_KIND: _holds},
        erase={"reason": ERASED_TEXT},
        keep={"subject_kind": _CODES, "hold_scope_key": "A keyed digest that names no record"},
    ),
    PersonalData(
        "retention.ErasureRequest",
        rows={ANY_KIND: _erasures},
        erase={"reason": ERASED_TEXT},
        keep={"subject_kind": _CODES, "previous_open_status": _CODES},
    ),
    PersonalData(
        "retention.AccountRelease",
        rows={"user": lambda subject: AccountRelease.objects.filter(user_id=subject.subject_id)},
        erase={"reason": ERASED_TEXT},
    ),
)
