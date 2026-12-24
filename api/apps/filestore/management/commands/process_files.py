"""Check uploaded files, write exports and remove files that are no longer needed.

Runs until it is told to stop; --once works through what is due and exits. Several copies can run together.
"""

from __future__ import annotations

import signal
import threading
from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand

from apps.filestore.worker import drain, run_until


class Command(BaseCommand):
    help = "Process uploaded files and exports."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--once", action="store_true", help="Work through what is due, then exit.")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["once"]:
            drain()
            return
        stop = threading.Event()
        for name in (signal.SIGTERM, signal.SIGINT):
            signal.signal(name, lambda *_: stop.set())
        run_until(stop)
