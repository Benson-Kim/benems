"""Finish trap responses that a stopped worker left open. Schedule it every few minutes."""

from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.detection.services.traps import handle_open_hits
from apps.platform.services.sweeps import fail_if_any


class Command(BaseCommand):
    help = "Finish open trap hits. Safe to run again."

    def handle(self, *args: Any, **options: Any) -> None:
        handled, failed = handle_open_hits(now=timezone.now())
        self.stdout.write(json.dumps({"trap_hits_handled": handled, "failed": failed}))
        fail_if_any(failed)
