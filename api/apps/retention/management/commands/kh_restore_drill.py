"""Bring a restored database into service, or rehearse it on a copy.

Closes every account, brings back the controls the backup lacks and re-applies them. Run it before any
web server connects. Run kh_ship_audit_worm --after-restore next, then kh_release_account per person.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection
from django.utils import timezone

from apps.platform.domain.errors import DomainError
from apps.platform.services.durable_store import FileStore, restore_control_store
from apps.retention.services.restore_runs import run_restore_drill


class Command(BaseCommand):
    help = "Close every account in a restored database, then replay all restore controls."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--confirm-database", required=True, help="Name of the connected database. This locks everyone out of it."
        )
        parser.add_argument(
            "--confirm-host", required=True, help="Address of the connected database server; a copy has the same name."
        )
        parser.add_argument("--resume", type=uuid.UUID, help="Continue the run with this id without closing accounts.")
        parser.add_argument("--controls", type=Path, help="Read the controls from this directory, for a rehearsal.")

    def handle(self, *args: Any, **options: Any) -> None:
        name = str(connection.settings_dict["NAME"])
        if options["confirm_database"] != name:
            raise CommandError(f"This is connected to {name!r}, not {options['confirm_database']!r}.")
        host = str(connection.settings_dict["HOST"])
        if options["confirm_host"] != host:
            raise CommandError(f"This is connected to the server {host!r}, not {options['confirm_host']!r}.")
        directory: Path | None = options["controls"]
        if directory is not None and not directory.is_dir():
            raise CommandError(f"{directory} is not a directory.")
        store = FileStore(directory) if directory is not None else restore_control_store()
        if store is None:
            raise CommandError("Set RESTORE_CONTROL_BUCKET or pass --controls: the backup lacks later controls.")
        try:
            report = run_restore_drill(
                store,
                now=timezone.now(),
                resume=options["resume"],
                on_closed=lambda run_id: self.stderr.write(f"Accounts closed. If this stops, add --resume {run_id}"),
            )
        except DomainError as exc:
            raise CommandError(exc.message) from None
        self.stdout.write(json.dumps(report.as_dict(), sort_keys=True))
        if not report.replay.source_is_complete:
            self.stderr.write(
                "The store is empty or lacks controls this backup has, so copying had stopped before the backup. "
                "Later revocations may be missing: review who has access before releasing accounts."
            )
        if not report.passed:
            raise CommandError("The restored database is not ready to be used.")
