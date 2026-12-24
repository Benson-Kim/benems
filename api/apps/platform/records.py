"""Abstract bases for records that people edit: a version for optimistic locking, and archiving."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import IntegrityError, models
from django.utils import timezone

from apps.platform.domain.errors import ConflictError

if TYPE_CHECKING:
    from apps.identity.models import AppUser


UNIQUE_VIOLATION = "23505"
ARCHIVE_FIELDS = ("archived_at", "archived_by", "archive_reason")


def apply_changes(record: models.Model, changes: Mapping[str, Any], names: Iterable[str]) -> list[str]:
    """Set the fields in ``names`` that ``changes`` mentions, and return which ones those are."""
    applied = [name for name in names if name in changes]
    for name in applied:
        value = changes[name]
        setattr(record, name, value.value if isinstance(value, Enum) else value)
    return applied


class VersionedRecord(models.Model):
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True

    def save_change(self, now: datetime, changed: Iterable[str]) -> None:
        """Save the fields named in ``changed`` with the next version, and leave every other column alone."""
        self.version += 1
        self.updated_at = now
        self.save(update_fields=[*changed, "version", "updated_at"])


class ArchivableRecord(VersionedRecord):
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    archive_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        abstract = True

    def assert_active(self) -> None:
        if self.archived_at is not None:
            raise ConflictError("This record is archived. Restore it before changing it.")

    def archive(self, by: AppUser, reason: str, now: datetime) -> None:
        if self.archived_at is not None:
            raise ConflictError("This record is already archived.")
        self.archived_at, self.archived_by, self.archive_reason = now, by, reason
        self.save_change(now, ARCHIVE_FIELDS)

    def restore(self, now: datetime) -> None:
        if self.archived_at is None:
            raise ConflictError("This record is not archived.")
        self.archived_at, self.archived_by, self.archive_reason = None, None, ""
        self.save_change(now, ARCHIVE_FIELDS)


def violated_constraint(error: IntegrityError) -> str:
    """The name of the constraint the database refused the change for, or "" when it names none."""
    return getattr(getattr(error.__cause__, "diag", None), "constraint_name", None) or ""


def is_duplicate(error: IntegrityError) -> bool:
    return getattr(error.__cause__, "sqlstate", "") == UNIQUE_VIOLATION
