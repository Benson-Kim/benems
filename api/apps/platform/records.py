"""Behaviour shared by records two people can edit: a version that refuses stale writes, and archiving."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol

from django.conf import settings
from django.db import IntegrityError, models
from django.db.models import Q
from django.utils import timezone

from apps.platform.domain.errors import ConflictError, PreconditionFailedError, ValidationError

if TYPE_CHECKING:
    from apps.identity.models import AppUser

MAX_REASON = 500
UNIQUE_VIOLATION = "23505"


class VersionGuard(Protocol):
    """The version a caller believes it is changing; check() refuses any other."""

    def check(self, version: int) -> None: ...


@dataclass(frozen=True, slots=True)
class ExpectedVersion:
    """A guard for callers that hold a version number rather than an If-Match header."""

    version: int

    def check(self, version: int) -> None:
        if version != self.version:
            raise PreconditionFailedError()


def breaks(error: IntegrityError, constraint: str) -> bool:
    """Whether ``error`` came from the named constraint rather than some other rule."""
    return constraint in str(error)


def violated_constraint(error: IntegrityError) -> str:
    """The name of the constraint the database refused the change for, or "" when it names none."""
    return getattr(getattr(error.__cause__, "diag", None), "constraint_name", None) or ""


def is_duplicate(error: IntegrityError) -> bool:
    return getattr(error.__cause__, "sqlstate", "") == UNIQUE_VIOLATION


def apply_changes(record: models.Model, changes: Mapping[str, Any], names: Iterable[str]) -> list[str]:
    """Set the fields in ``names`` that ``changes`` mentions, and return which ones those are."""
    applied = [name for name in names if name in changes]
    for name in applied:
        value = changes[name]
        setattr(record, name, value.value if isinstance(value, Enum) else value)
    return applied


def archive_state_is_consistent(name: str) -> models.CheckConstraint:
    """An archived record says when and why; an active one carries neither."""
    return models.CheckConstraint(
        condition=(Q(archived_at__isnull=True) & Q(archive_reason=""))
        | (Q(archived_at__isnull=False) & ~Q(archive_reason="")),
        name=name,
    )


# For an erasure, which changes a record without going through save_revision: a copy read before it is out of date.
NEXT_REVISION: Mapping[str, Callable[[Any], object]] = {
    "version": lambda record: record.version + 1,
    "updated_at": lambda record: timezone.now(),
}


class Versioned(models.Model):
    """The version fields alone, for a record identified by the one it extends."""

    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True

    def apply(self, values: Mapping[str, object]) -> tuple[str, ...]:
        """Set the given fields and return the names whose value changed."""
        changed = tuple(name for name, value in values.items() if getattr(self, name) != value)
        for name in changed:
            setattr(self, name, values[name])
        return changed

    def save_revision(self, fields: Iterable[str], now: datetime) -> None:
        """Save the named fields as the next version. The caller holds the row's lock."""
        self.version += 1
        self.updated_at = now
        self.save(update_fields=[*fields, "version", "updated_at"])


class VersionedRecord(Versioned):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class ArchivableRecord(VersionedRecord):
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    archive_reason = models.CharField(max_length=MAX_REASON, blank=True)

    class Meta:
        abstract = True

    def require_active(self) -> None:
        if self.archived_at is not None:
            raise ConflictError("This record is archived. Restore it before changing it.")

    def require_archivable(self, reason: str) -> str:
        """The reason as it will be kept. Raises before anything on the record has changed."""
        if self.archived_at is not None:
            raise ConflictError("This record is already archived.")
        cleaned = reason.strip()
        if not cleaned:
            raise ValidationError("Give a reason for archiving this record.")
        return cleaned

    def archive(self, actor: AppUser, reason: str, now: datetime) -> None:
        self.archive_reason = self.require_archivable(reason)
        self.archived_at = now
        self.archived_by = actor
        self.save_revision(("archived_at", "archived_by", "archive_reason"), now)

    def restore(self, now: datetime) -> None:
        if self.archived_at is None:
            raise ConflictError("This record is not archived.")
        self.archived_at = None
        self.archived_by = None
        self.archive_reason = ""
        self.save_revision(("archived_at", "archived_by", "archive_reason"), now)
