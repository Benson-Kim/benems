"""The cache table shared by every worker. It holds sign-in limits and used codes, so only the system may
read or write it, and each operation says so to the database."""

from __future__ import annotations

from typing import Any

from django.core.cache.backends.db import DatabaseCache

from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


class SharedCache(DatabaseCache):
    def get_many(self, *args: Any, **kwargs: Any) -> Any:
        with rls_transaction(SYSTEM_CONTEXT):
            return super().get_many(*args, **kwargs)

    def has_key(self, *args: Any, **kwargs: Any) -> Any:
        with rls_transaction(SYSTEM_CONTEXT):
            return super().has_key(*args, **kwargs)

    def clear(self) -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            super().clear()

    def _base_set(self, *args: Any, **kwargs: Any) -> Any:
        with rls_transaction(SYSTEM_CONTEXT):
            return super()._base_set(*args, **kwargs)  # type: ignore[misc]

    def _base_delete_many(self, *args: Any, **kwargs: Any) -> Any:
        with rls_transaction(SYSTEM_CONTEXT):
            return super()._base_delete_many(*args, **kwargs)  # type: ignore[misc]
