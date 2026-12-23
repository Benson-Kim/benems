"""Browser sessions. A session row lets its holder act as the account, so only the system may read or write
one, and each operation says so to the database."""

from __future__ import annotations

from typing import Any

from django.contrib.sessions.backends.db import SessionStore as DatabaseSessionStore

from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


class SessionStore(DatabaseSessionStore):
    def _get_session_from_db(self) -> Any:
        with rls_transaction(SYSTEM_CONTEXT):
            return super()._get_session_from_db()  # type: ignore[misc]

    def exists(self, session_key: str) -> bool:
        with rls_transaction(SYSTEM_CONTEXT):
            return bool(super().exists(session_key))

    def save(self, must_create: bool = False) -> None:
        if self.session_key is None:
            # create() saves under a new key and retries on a collision, each time in its own transaction.
            self.create()
            return
        with rls_transaction(SYSTEM_CONTEXT):
            super().save(must_create=must_create)

    def delete(self, session_key: str | None = None) -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            super().delete(session_key)

    @classmethod
    def clear_expired(cls) -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            super().clear_expired()
