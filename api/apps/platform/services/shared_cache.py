"""The cache table shared by every worker. It holds sign-in limits and used codes, so only the system may
read or write it, and each operation says so to the database.

Values are stored as JSON, never in a format that can run code when it is read back. A stored value that is
not valid JSON is an error and not a missing key: a lost counter would lift the sign-in limit it keeps.

Keys are stored hashed, because the key of a sign-in limit holds a network address.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, NoReturn

from django.core.cache.backends.base import DEFAULT_TIMEOUT
from django.core.cache.backends.db import DatabaseCache
from django.core.exceptions import ImproperlyConfigured
from django.db import DEFAULT_DB_ALIAS, connection
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

TABLE = "platform_cache"
_KEY_SALT = "benems.shared-cache-key"
_NEVER = datetime.max.replace(microsecond=0, tzinfo=UTC)


class UnreadableCacheValueError(RuntimeError):
    """A row of the cache table does not hold a value this server could have written."""


def _refuse_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is not JSON")


def encode_value(value: object) -> str:
    """``value`` as JSON, or a TypeError when it would not read back as the same value."""
    try:
        text = json.dumps(value, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError):
        raise TypeError("Only plain JSON values can be cached.") from None
    if json.loads(text) != value:
        raise TypeError("This value would change when read back from the cache.")
    return text


def decode_value(text: str) -> Any:
    try:
        return json.loads(text, parse_constant=_refuse_constant)
    except (ValueError, RecursionError):
        # Without the text: it is not trusted, and must not reach the logs.
        raise UnreadableCacheValueError("A cache entry is not valid JSON.") from None


class SharedCache(DatabaseCache):
    def __init__(self, table: str, params: dict[str, Any]) -> None:
        if table != TABLE:
            raise ImproperlyConfigured(f"The shared cache is stored in {TABLE}.")
        super().__init__(table, params)

    def make_key(self, key: str, version: int | None = None) -> str:
        return salted_hmac(_KEY_SALT, super().make_key(key, version=version), algorithm="sha256").hexdigest()

    def get_many(self, keys: Iterable[Any], version: int | None = None) -> dict[Any, Any]:
        wanted = {self.make_and_validate_key(key, version=version): key for key in keys}
        if not wanted:
            return {}
        now = timezone.now()
        with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
            cursor.execute(
                "SELECT cache_key, value, expires FROM platform_cache WHERE cache_key = ANY(%s)", [list(wanted)]
            )
            rows = cursor.fetchall()
            if any(expires <= now for _, _, expires in rows):
                cursor.execute(
                    "DELETE FROM platform_cache WHERE cache_key = ANY(%s) AND expires <= %s", [list(wanted), now]
                )
        return {wanted[key]: decode_value(text) for key, text, expires in rows if expires > now}

    def has_key(self, *args: Any, **kwargs: Any) -> Any:
        with rls_transaction(SYSTEM_CONTEXT):
            return super().has_key(*args, **kwargs)

    def clear(self) -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            super().clear()

    def _base_set(self, mode: str, key: str, value: object, timeout: Any = DEFAULT_TIMEOUT) -> bool:
        ends = self.get_backend_timeout(timeout)
        expires = _NEVER if ends is None else datetime.fromtimestamp(ends, tz=UTC)
        now = timezone.now()
        with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
            if mode == "touch":
                cursor.execute(
                    "UPDATE platform_cache SET expires = %s WHERE cache_key = %s AND expires > %s", [expires, key, now]
                )
                return bool(cursor.rowcount)
            text = encode_value(value)
            self._make_room(cursor, now)
            if mode == "add":
                # One statement, so of two workers adding the same key only one is told it did.
                cursor.execute(
                    "INSERT INTO platform_cache (cache_key, value, expires) VALUES (%s, %s, %s)"
                    " ON CONFLICT (cache_key) DO UPDATE SET value = EXCLUDED.value, expires = EXCLUDED.expires"
                    " WHERE platform_cache.expires <= %s",
                    [key, text, expires, now],
                )
            else:
                cursor.execute(
                    "INSERT INTO platform_cache (cache_key, value, expires) VALUES (%s, %s, %s)"
                    " ON CONFLICT (cache_key) DO UPDATE SET value = EXCLUDED.value, expires = EXCLUDED.expires",
                    [key, text, expires],
                )
            return bool(cursor.rowcount)

    def _make_room(self, cursor: Any, now: datetime) -> None:
        cursor.execute("SELECT count(*) FROM platform_cache")
        entries = cursor.fetchone()[0]
        if entries > self._max_entries:
            self._cull(DEFAULT_DB_ALIAS, cursor, now, entries)  # type: ignore[attr-defined]

    def _base_delete_many(self, *args: Any, **kwargs: Any) -> Any:
        with rls_transaction(SYSTEM_CONTEXT):
            return super()._base_delete_many(*args, **kwargs)  # type: ignore[misc]
