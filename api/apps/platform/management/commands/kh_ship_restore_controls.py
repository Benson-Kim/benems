"""Copy restore controls that have not reached the separate store yet. Schedule it every minute."""

from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.platform.services.durable_store import restore_control_store
from apps.platform.services.restore_controls import export_pending_controls


class Command(BaseCommand):
    help = "Copy pending restore controls to the store outside the database. Safe to run again."

    def handle(self, *args: Any, **options: Any) -> None:
        store = restore_control_store()
        if store is None:
            raise CommandError("Set RESTORE_CONTROL_BUCKET or RESTORE_CONTROL_DIRECTORY.")
        self.stdout.write(json.dumps({"restore_controls_copied": export_pending_controls(store, now=timezone.now())}))
