"""Count money recorded before the ledger existed. Add the fiscal years of that money first, or it is counted on a
later day; the report says how often. Safe to run again."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.finance.services.history import post_history


class Command(BaseCommand):
    help = "Post fund pool movements and event records that have no entry in the general ledger yet."

    def handle(self, *args: Any, **options: Any) -> None:
        self.stdout.write(json.dumps(asdict(post_history(now=timezone.now())), sort_keys=True))
