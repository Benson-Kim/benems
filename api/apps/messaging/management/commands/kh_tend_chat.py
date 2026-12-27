"""Prepare the table of messages for the months ahead, take people out whose access ended, and remove what is past its
time. Schedule it; safe to run twice or together."""

from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.messaging.services.chat.upkeep import tend_chat
from apps.platform.services.sweeps import fail_if_any


class Command(BaseCommand):
    help = "Keep conversations usable and clear what they no longer need."

    def handle(self, *args: Any, **options: Any) -> None:
        done, failed = tend_chat(timezone.now())
        self.stdout.write(json.dumps({"chat": done, "failed": failed}, sort_keys=True))
        fail_if_any(failed)
