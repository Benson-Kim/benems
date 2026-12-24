"""Delete expired records: stored responses, sent messages, read marks, ended sessions and old import values."""

from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.retention.services.purge import purge_expired


class Command(BaseCommand):
    help = "Delete records whose purpose has ended. Safe to run again."

    def handle(self, *args: Any, **options: Any) -> None:
        self.stdout.write(json.dumps({"purged": purge_expired(now=timezone.now())}, sort_keys=True))
