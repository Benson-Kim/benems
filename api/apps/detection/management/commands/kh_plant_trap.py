"""Create a trap identifier. It is printed once and never stored; put it only where someone copying
records in bulk would find it, never where staff work."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.utils import timezone

from apps.detection.services.traps import create_trap


class Command(BaseCommand):
    help = "Create a trap identifier and print it once."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--placement", required=True, help="Where it will be put, without the identifier itself.")

    def handle(self, *args: Any, **options: Any) -> None:
        trap, identifier = create_trap(options["placement"], now=timezone.now())
        self.stdout.write(f"Trap {trap.pk}: {identifier}")
        self.stdout.write("Shown once. Anyone signed in who asks the API for this identifier is locked out.")
