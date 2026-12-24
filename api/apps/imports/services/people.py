"""Finding the uploaded rows that are about one person."""

from __future__ import annotations

from django.db.models import Q, QuerySet

from apps.imports.models import ImportRow, SourceIdentity
from apps.platform.services.personal_data import Subject, mentioning

_mentions = mentioning(ImportRow, "values", "source_key")


def rows_about(subject: Subject, *, within: QuerySet[ImportRow] | None = None) -> QuerySet[ImportRow]:
    """Rows that became this person, carry a key the person is known under, or name them, applied or not."""
    rows = ImportRow.objects.all() if within is None else within
    known_keys = SourceIdentity.objects.filter(target_id=subject.subject_id).values("key_digest")
    return rows.filter(
        Q(target_id=subject.subject_id) | Q(key_digest__in=known_keys) | Q(pk__in=_mentions(subject).values("pk"))
    )
