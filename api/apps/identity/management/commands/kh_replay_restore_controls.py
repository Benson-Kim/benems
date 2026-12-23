"""After a database restore, re-apply every recorded deactivation and revocation."""

from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.identity.services.restore import replay_restore_controls


class Command(BaseCommand):
    help = "Replay restore tombstones (ADR-030). Idempotent; prints a JSON summary."

    def handle(self, *args: Any, **options: Any) -> None:
        summary = replay_restore_controls(now=timezone.now())
        self.stdout.write(json.dumps({"restore_controls": summary.as_dict()}, sort_keys=True))
