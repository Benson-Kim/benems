from __future__ import annotations

import logging
from typing import Any

from django.apps import AppConfig
from django.core.signals import request_finished
from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.signals import connection_created
from psycopg.pq import TransactionStatus

from apps.platform.services.database_role import check_new_connection

logger = logging.getLogger(__name__)


def _transaction_left_open(connection: BaseDatabaseWrapper) -> bool:
    if connection.in_atomic_block:
        # A test case opens an atomic block of its own around every request.
        return any(not getattr(block, "_from_testcase", False) for block in connection.atomic_blocks)
    if connection.connection is None:
        return False
    if not connection.autocommit:
        return True
    info = getattr(connection.connection, "info", None)
    return info is not None and info.transaction_status != TransactionStatus.IDLE


def ensure_no_open_transaction(sender: object, **kwargs: Any) -> None:
    """After every request, make sure no transaction (and so no RLS setting) outlives it.

    A pooled connection that kept an open transaction would carry the last actor's
    transaction-local settings into the next request. If one is found it is logged and the
    connection is closed, which makes the database roll the transaction back.
    """
    for connection in connections.all(initialized_only=True):
        if _transaction_left_open(connection):
            logger.error("Request finished inside an open transaction on %r; closing the connection.", connection.alias)
            connection.close()


class PlatformConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.platform"
    label = "platform"
    verbose_name = "Platform"

    def ready(self) -> None:
        request_finished.connect(ensure_no_open_transaction, dispatch_uid="platform.ensure_no_open_transaction")
        connection_created.connect(check_new_connection, dispatch_uid="platform.check_new_connection")
