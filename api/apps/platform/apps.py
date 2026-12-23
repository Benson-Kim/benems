from __future__ import annotations

import logging
from typing import Any

from django.apps import AppConfig
from django.core.signals import request_finished
from django.db import connections

logger = logging.getLogger(__name__)


def _open_application_atomic_block(alias: str) -> bool:
    """True when the connection is inside an atomic block that a test case did not open."""
    connection = connections[alias]
    if not connection.in_atomic_block:
        return False
    return any(not getattr(block, "_from_testcase", False) for block in connection.atomic_blocks)


def ensure_no_open_transaction(sender: object, **kwargs: Any) -> None:
    """After every request, make sure no transaction (and so no RLS setting) outlives it.

    A pooled connection (CONN_MAX_AGE) that kept an open transaction would carry the last actor's
    transaction-local settings into the next request. If one is found it is logged and the
    connection is closed, which makes PostgreSQL roll the transaction back.
    """
    for connection in connections.all(initialized_only=True):
        if _open_application_atomic_block(connection.alias):
            logger.error("Request finished inside an open transaction on %r; closing the connection.", connection.alias)
            connection.close()


class PlatformConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.platform"
    label = "platform"
    verbose_name = "Platform"

    def ready(self) -> None:
        request_finished.connect(ensure_no_open_transaction, dispatch_uid="platform.ensure_no_open_transaction")
