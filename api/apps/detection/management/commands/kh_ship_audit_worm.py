"""Sign new audit events and ship them to the write-once bucket. Schedule it; it is safe to run again."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.detection.services.audit_sealing import AuditSealingError, ship_audit_batches
from apps.detection.services.signing import KeyServiceSigner
from apps.platform.services.durable_store import ObjectStore, StoredObjectDiffersError


class Command(BaseCommand):
    help = "Ship signed audit batches to the locked audit bucket."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--after-restore", action="store_true", help="Run once with this after the database was restored."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.AUDIT_WORM_BUCKET or not settings.AUDIT_SIGNING_KEY_ID:
            raise CommandError("Set AUDIT_WORM_BUCKET and AUDIT_SIGNING_KEY_ID.")
        try:
            summary = ship_audit_batches(
                ObjectStore(settings.AUDIT_WORM_BUCKET, locked=True),
                KeyServiceSigner(settings.AUDIT_SIGNING_KEY_ID),
                now=timezone.now(),
                after_restore=options["after_restore"],
            )
        except StoredObjectDiffersError as exc:
            raise CommandError(
                f"{exc} If this database was restored from a backup, run once with --after-restore. Otherwise "
                "treat it as tampering."
            ) from None
        except AuditSealingError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps({"audit_batches": asdict(summary)}, sort_keys=True))
