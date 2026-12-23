"""The current request id, kept in a context variable so log records can carry it.

Kept free of model imports: the logging configuration loads RequestIdLogFilter before models are ready.
"""

from __future__ import annotations

import contextvars
import logging

current_request_id: contextvars.ContextVar[str] = contextvars.ContextVar("current_request_id", default="")


class RequestIdLogFilter(logging.Filter):
    """Adds the current request id to every log record as ``request_id``."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id.get() or "-"
        return True
