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
            help="Without a readable --source, close every account to sign-in and exit with an error. "
            "Running again with a complete --source opens them.",
        )

    def _report(self, summary: ReplaySummary) -> None:
        self.stdout.write(json.dumps({"restore_controls": summary.as_dict()}, sort_keys=True))

    def _hold(self, why: str) -> None:
        self._report(hold_unproven_accounts(now=timezone.now()))
        raise CommandError(f"{why} Every account is closed to sign-in until this runs with a complete --source.")

    def handle(self, *args: Any, **options: Any) -> None:
        source: Path | None = options["source"]
        fail_closed: bool = options["fail_closed"]
        external = None
        if source is not None:
            try:
                external = read_tombstones(source)
            except ValidationError as exc:
                if fail_closed:
                    self._hold(exc.message)
                raise CommandError(exc.message) from None
        summary = replay_restore_controls(now=timezone.now(), external=external)
        self._report(summary)
        if external is not None and not summary.source_is_complete:
            stale = "The --source is empty or lacks controls this database has, so it is not a current copy."
            if fail_closed:
                self._hold(stale)
            raise CommandError(f"{stale} Its controls were applied, but accounts closed to sign-in stay closed.")
        if external is None and fail_closed:
            self._hold("No --source was given, so changes made after the backup are unknown.")
