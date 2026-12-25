"""Queue due reminders and empty expired operations packs. Schedule it; safe to run twice or together."""

from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.missions.services.packs import empty_expired_packs
from apps.missions.services.reminders import queue_due_reminders


class Command(BaseCommand):
    help = "Queue the reminders that are due and remove what expired operations packs held."

    def handle(self, *args: Any, **options: Any) -> None:
        now = timezone.now()
        done = {"reminders_queued": queue_due_reminders(now=now), "packs_emptied": empty_expired_packs(now=now)}
        self.stdout.write(json.dumps(done, sort_keys=True))
