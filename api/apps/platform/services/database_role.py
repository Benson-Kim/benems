"""Refuses a database account that row-level security does not bind.

Whoever owns a table can read all of it or switch its protection off, and a lookup that runs with the owner's rights
relies on nobody else having them. ``infra/database/roles.sql`` creates one account that owns the tables and one that
serves. This stops the server when it is given the wrong one.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import OperationalError, connection
from django.db.backends.base.base import BaseDatabaseWrapper

logger = logging.getLogger(__name__)

_is_changing_tables: ContextVar[bool] = ContextVar("is_changing_tables", default=False)

# Asked of the account that signed in and of every role it belongs to, because it can act as any of them.
_POWERS = """
    SELECT session_user,
           COALESCE(bool_or(r.rolsuper), false),
           COALESCE(bool_or(r.rolbypassrls), false),
           COALESCE(bool_or(EXISTS (
               SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND c.relowner = r.oid
           )), false)
    FROM pg_roles r
    WHERE pg_has_role(session_user, r.oid, 'MEMBER')
"""


class UnsafeDatabaseRoleError(ImproperlyConfigured):
    """The database account could read or change records that row-level security keeps from people."""


@contextmanager
def changing_tables() -> Iterator[None]:
    """For migrations, the one task that must connect as the owner of the tables."""
    token = _is_changing_tables.set(True)
    try:
        yield
    finally:
        _is_changing_tables.reset(token)


def _require_bound_role(opened: BaseDatabaseWrapper) -> None:
    with opened.cursor() as cursor:
        cursor.execute(_POWERS)
        role, *powers = cursor.fetchone()
    names = ("superuser", "bypasses_row_security", "owns_tables")
    if reasons := [name for name, has_it in zip(names, powers, strict=True) if has_it]:
        logger.error(
            "The database account is not bound by row-level security",
            extra={"event": "unsafe_database_role", "database_role": role, "reasons": reasons},
        )
        raise UnsafeDatabaseRoleError(
            f"The server may not run as the database account {role} ({', '.join(reasons)}). See infra/README.md."
        )


def check_new_connection(sender: object, connection: BaseDatabaseWrapper, **kwargs: Any) -> None:
    if not settings.REQUIRE_BOUND_DATABASE_ROLE or _is_changing_tables.get() or connection.vendor != "postgresql":
        return
    try:
        _require_bound_role(connection)
    except BaseException:
        # Left open, it would serve the next query without being checked again.
        connection.close()
        raise


def check_before_serving() -> None:
    """Stop a web process while it starts, so a deployment with the wrong account never replaces a working one.

    A database that cannot be reached is no reason to stop: every connection is checked again when it opens."""
    if not settings.REQUIRE_BOUND_DATABASE_ROLE:
        return
    try:
        connection.ensure_connection()
    except OperationalError:
        logger.warning("The database could not be reached at startup", extra={"event": "database_unreachable"})
    finally:
        connection.close()
