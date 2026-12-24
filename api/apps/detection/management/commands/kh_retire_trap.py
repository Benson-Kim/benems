"""Retire a trap whose identifier may have become known, before it locks out someone innocent."""

from __future__ import annotations

import uuid
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.detection.services.traps import retire_trap
from apps.platform.domain.errors import DomainError


class Command(BaseCommand):
    help = "Retire a trap, so that naming its identifier has no effect."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--trap", type=uuid.UUID, required=True, help="Its record id, as shown by kh_plant_trap and in the alert."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            trap = retire_trap(options["trap"], now=timezone.now())
        except DomainError as exc:
            raise CommandError(exc.message) from None
        self.stdout.write(f"Trap {trap.pk} is retired.")
