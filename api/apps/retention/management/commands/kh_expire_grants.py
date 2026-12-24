"""Close grants whose end date has passed and end the affected sessions. Schedule it; safe to run twice or together."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.platform.services.sweeps import fail_if_any
from apps.retention.services.grant_expiry import expire_grants


class Command(BaseCommand):
    help = "Close expired grants and end the sessions of the people who held them."

    def handle(self, *args: Any, **options: Any) -> None:
        summary = expire_grants(now=timezone.now())
        self.stdout.write(json.dumps({"expired": asdict(summary)}, sort_keys=True))
        fail_if_any(summary.failed)
