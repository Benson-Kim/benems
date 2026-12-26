"""What every record that belongs to one event carries."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from apps.identity.domain.roles import ScopeType


class EventRecord(models.Model):
    """The migration ties (event_id, event_scope_kind) to the registry of scopes, so an id of a school or of
    a retreat day can never stand in for an event."""

    event_id = models.UUIDField()
    event_scope_kind = models.CharField(max_length=32, default=ScopeType.EVENT.value, editable=False)

    class Meta:
        abstract = True


def names_an_event(name: str) -> models.CheckConstraint:
    return models.CheckConstraint(condition=Q(event_scope_kind=ScopeType.EVENT.value), name=name)
