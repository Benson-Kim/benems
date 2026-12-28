"""Steps that follow from saved work, such as telling another server about it."""

from __future__ import annotations

import logging
from collections.abc import Callable

from django.db import transaction

logger = logging.getLogger(__name__)


def after_commit[**P](step: Callable[P, object], *args: P.args, **kwargs: P.kwargs) -> None:
    """Runs the step once the transaction commits. The work itself is saved by then, so a step that fails is logged
    and stops neither the request nor the steps after it."""

    def run() -> None:
        try:
            step(*args, **kwargs)
        except Exception:
            name = getattr(step, "__qualname__", type(step).__qualname__)
            logger.exception("A step after a commit failed", extra={"event": "after_commit_failed", "step": name})

    transaction.on_commit(run)
