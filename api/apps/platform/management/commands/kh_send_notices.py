"""Mail the notices that are due. Schedule it every five minutes; safe to run twice or together."""

from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.platform.services.notices import send_due_notices


class Command(BaseCommand):
    help = "Mail the notices that are due: invitations, and requests to choose a new password."

    def handle(self, *args: Any, **options: Any) -> None:
        self.stdout.write(json.dumps(send_due_notices(now=timezone.now()), sort_keys=True))
