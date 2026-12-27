"""What an app says about the places access is given in.

Some places are nobody's business but their own people's, not even that they exist. Others stop accepting a role. The
app that owns such places registers a rule from its AppConfig.ready(), because this one cannot know them.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from django.db.models import Q, QuerySet

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError

# The ids of places this person may not learn of. Called inside the access they chose, and read as the system.
HiddenPlaces = Callable[[AppUser, datetime], QuerySet[Any, Any]]
# Why the role can no longer be given in this place, or None. Called with the place held.
ClosedRole = Callable[[Role, uuid.UUID], str | None]
_hidden: dict[str, HiddenPlaces] = {}
# Whether what the role opened in this place is closed to whoever still holds it.
EndedAccess = Callable[[Role, uuid.UUID], bool]
# Whether the person speaks for whoever this place is about, and so takes no part in the staff's side of it.
Represents = Callable[[AppUser, uuid.UUID, datetime], bool]
_closed: dict[str, ClosedRole] = {}
_ended: dict[str, EndedAccess] = {}
_represents: dict[str, Represents] = {}


def register_hidden_places(name: str, rule: HiddenPlaces) -> None:
    _hidden[name] = rule


def register_closed_role(name: str, rule: ClosedRole) -> None:
    _closed[name] = rule


def register_ended_access(name: str, rule: EndedAccess) -> None:
    _ended[name] = rule


def register_representatives(name: str, rule: Represents) -> None:
    _represents[name] = rule


def names_no_hidden_place(actor: AppUser, now: datetime, field: str = "scope_id") -> Q:
    """Rows whose place the person may know of, so that a list never tells them of another."""
    known = Q()
    for rule in _hidden.values():
        known &= ~Q(**{f"{field}__in": rule(actor, now)})
    return known


def refuse_closed_role(role: Role, scope_id: uuid.UUID | None) -> None:
    if scope_id is None:
        return
    for rule in _closed.values():
        reason = rule(role, scope_id)
        if reason is not None:
            raise ConflictError(reason)


def access_has_ended(role: Role, scope_id: uuid.UUID | None) -> bool:
    return scope_id is not None and any(rule(role, scope_id) for rule in _ended.values())


def speaks_for(actor: AppUser, scope_id: uuid.UUID | None, now: datetime) -> bool:
    return scope_id is not None and any(rule(actor, scope_id, now) for rule in _represents.values())
