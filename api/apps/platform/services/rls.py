"""Row-level security context for the production database.

The actor is written into transaction-local settings with set_config(..., true), never a session-wide
SET, so pooled connections can never carry one request's actor into the next. On engines
without row-level security the context manager is a plain transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from django.db import DEFAULT_DB_ALIAS, connections, transaction

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser, AnonymousUser

RLS_SETTINGS = ("app.actor_id", "app.actor_role", "app.scope_kind", "app.scope_ref", "app.is_system")


@dataclass(frozen=True, slots=True)
class ActorContext:
    actor_id: uuid.UUID | None
    role: str
    scope_kind: str
    scope_ref: str
    is_system: bool = False

    def as_settings(self) -> dict[str, str]:
        return {
            "app.actor_id": str(self.actor_id) if self.actor_id else "",
            "app.actor_role": self.role,
            "app.scope_kind": self.scope_kind,
            "app.scope_ref": self.scope_ref,
            "app.is_system": "on" if self.is_system else "off",
        }

    def as_system(self) -> ActorContext:
        return replace(self, is_system=True)


SYSTEM_CONTEXT = ActorContext(actor_id=None, role="system", scope_kind="system", scope_ref="", is_system=True)


def actor_context_for_user(user: AbstractBaseUser | AnonymousUser | None) -> ActorContext | None:
    """Build the context from the authenticated user only; request headers are never consulted."""
    if user is None or not user.is_authenticated:
        return None
    actor_id = user.pk if isinstance(user.pk, uuid.UUID) else uuid.UUID(str(user.pk))
    return ActorContext(actor_id=actor_id, role="", scope_kind="self", scope_ref="")


def _apply(using: str, values: dict[str, str]) -> None:
    with connections[using].cursor() as cursor:
        for name, value in values.items():
            cursor.execute("SELECT set_config(%s, %s, true)", [name, value])


def _read(using: str) -> dict[str, str]:
    values: dict[str, str] = {}
    with connections[using].cursor() as cursor:
        for name in RLS_SETTINGS:
            cursor.execute("SELECT current_setting(%s, true)", [name])
            row = cursor.fetchone()
            values[name] = (row[0] if row else None) or ""
    return values


@contextmanager
def rls_transaction(ctx: ActorContext, using: str = DEFAULT_DB_ALIAS) -> Iterator[None]:
    """Run the block in a transaction whose RLS settings name ``ctx``.

    When nested inside an outer transaction the previous settings are restored on a clean exit, so a
    short system-scoped block (for example writing an audit event) never widens the caller's access.
    On an exception the savepoint or transaction rolls back, which also undoes set_config.
    """
    with transaction.atomic(using=using):
        if connections[using].vendor != "postgresql":
            yield
            return
        previous = _read(using)
        _apply(using, ctx.as_settings())
        yield
        _apply(using, previous)
