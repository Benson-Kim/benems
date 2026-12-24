"""After a database restore, re-apply every recorded deactivation, revocation and MFA reset."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.identity.services.restore import (
    ReplaySummary,
    hold_unproven_accounts,
    read_tombstones,
    replay_restore_controls,
)
from apps.platform.domain.errors import ValidationError


class Command(BaseCommand):
    help = "Re-apply security changes made after the backup was taken. Safe to run again; prints a JSON summary."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--source",
            type=Path,
            help="JSON array of tombstones kept outside the database (id, control_type, target_id, reason, "
            "applied_at). A complete replay needs it: the backup lacks everything recorded after it.",
        )
        parser.add_argument(
            "--fail-closed",
            action="store_true",
            help="Close every account to sign-in before replaying, whatever the --source holds. No command "
            "or endpoint here opens them again: that takes the approval of two custodians.",
        )

    def _report(self, summary: ReplaySummary) -> None:
        self.stdout.write(json.dumps({"restore_controls": summary.as_dict()}, sort_keys=True))

    def handle(self, *args: Any, **options: Any) -> None:
        path: Path | None = options["source"]
        # Closed first, so that a replay that fails leaves nobody signed in on restored access.
        held = hold_unproven_accounts(now=timezone.now()) if options["fail_closed"] else None
        try:
            external = read_tombstones(path) if path is not None else None
        except ValidationError as exc:
            if held is not None:
                self._report(held)
            raise CommandError(exc.message) from None
        summary = replay_restore_controls(now=timezone.now(), external=external)
        summary.accounts_held = held.accounts_held if held is not None else 0
        self._report(summary)
        if external is not None and not summary.source_is_complete:
            raise CommandError(
                "The --source is empty or lacks controls this database has, so it is older than the backup. "
                "Its controls were applied; run this again with a newer copy."
            )
        if external is None and held is not None:
            raise CommandError("No --source was given, so changes made after the backup are unknown.")
