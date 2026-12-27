"""Open a case for each beneficiary who came of age. Schedule it daily; safe to run twice or together."""

from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.beneficiaries.services.majority_transition import queue_majority_transitions


class Command(BaseCommand):
    help = "Queue the beneficiaries whose age must be confirmed because they are, or may be, adults."

    def handle(self, *args: Any, **options: Any) -> None:
        queued = queue_majority_transitions(now=timezone.now())
        self.stdout.write(json.dumps({"majority_cases_queued": queued}))
