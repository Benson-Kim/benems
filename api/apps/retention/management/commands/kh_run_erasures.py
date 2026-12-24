"""Carry out approved erasure requests, and finish any that stopped halfway."""

from __future__ import annotations

import json
import logging
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.platform.domain.errors import DomainError
from apps.platform.services.durable_store import restore_control_store
from apps.retention.services.erasure import approved_erasures, run_erasure

logger = logging.getLogger("apps.retention")


class Command(BaseCommand):
    help = "Carry out approved erasure requests."

    def handle(self, *args: Any, **options: Any) -> None:
        store = restore_control_store()
        if store is None:
            raise CommandError("Set RESTORE_CONTROL_BUCKET: an erasure must be recorded outside the database first.")
        completed = 0
        failed: dict[str, dict[str, Any]] = {}
        for request_id in approved_erasures():
            try:
                run_erasure(request_id, store, now=timezone.now())
                completed += 1
            except DomainError as exc:
                failed[str(request_id)] = {"code": exc.code, "message": exc.message, **exc.details}
            except Exception:
                logger.exception("Erasure failed", extra={"request_id": str(request_id)})
                failed[str(request_id)] = {"code": "unexpected_error"}
        self.stdout.write(json.dumps({"erasures": {"completed": completed, "failed": failed}}, sort_keys=True))
        if failed:
            raise CommandError(f"{len(failed)} erasure(s) could not be completed.")
