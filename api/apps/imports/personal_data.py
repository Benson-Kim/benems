from __future__ import annotations

from django.db.models import QuerySet

from apps.imports.models import ImportRow, SourceIdentity
from apps.imports.services.people import rows_about
from apps.platform.services.personal_data import ANY_KIND, PersonalData, Subject, registry

_CODES = "Holds codes and identifiers only"


def _rows_to_erase(subject: Subject) -> QuerySet[ImportRow]:
    """An upload holds these locks while it stores its rows. One that overlaps an erasure has therefore either
    finished, so its rows are found here, or sees that the person is erased and is refused."""
    list(SourceIdentity.objects.select_for_update().filter(target_id=subject.subject_id).order_by("pk"))
    return rows_about(subject)


registry.declare(
    PersonalData("imports.ImportBatch", keep={"kind": _CODES, "source": _CODES, "preview_digest": _CODES}),
    PersonalData(
        "imports.ImportRow",
        rows={ANY_KIND: _rows_to_erase},
        erase={"source_key": "", "values": lambda row: {"erased": True}, "errors": lambda row: []},
        keep={"cleaned_fields": _CODES, "key_digest": "A keyed digest"},
    ),
    PersonalData(
        "imports.SourceIdentity",
        rows={ANY_KIND: lambda subject: SourceIdentity.objects.filter(target_id=subject.subject_id)},
        erase={"erased": True},
        keep={"kind": _CODES, "source": _CODES, "key_digest": "Stops an old file from bringing the person back"},
    ),
)
