"""Watch over open calls until told to stop; --once makes one round and exits. Several copies can run together."""

from __future__ import annotations

import signal
import threading
from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.calls.services.watching import check_calls, close_left_rooms, end_overdue_pauses, watch_until


class Command(BaseCommand):
    help = "Keep open calls in line with who may be in them."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--once", action="store_true", help="Make one round, then exit.")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["once"]:
            end_overdue_pauses(timezone.now())
            check_calls(timezone.now())
            close_left_rooms()
            return
        stop = threading.Event()
        for name in (signal.SIGTERM, signal.SIGINT):
            signal.signal(name, lambda *_: stop.set())
        watch_until(stop)
