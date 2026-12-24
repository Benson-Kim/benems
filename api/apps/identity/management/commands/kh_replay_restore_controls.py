"""After a database restore, re-apply every recorded control, including those only the separate store has."""

from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.identity.services.restore import ReplaySummary, hold_unproven_accounts, replay_restore_controls
from apps.platform.services.durable_store import restore_control_store


class Command(BaseCommand):
    help = (
        "Re-apply security changes made after the backup was taken. Safe to run again; prints a JSON summary. "
        "Never opens an account: use kh_release_account for that."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--fail-closed",
            action="store_true",
            help="Close every account to sign-in before replaying, whatever the store outside the database holds.",
        )

    def _report(self, summary: ReplaySummary) -> None:
        self.stdout.write(json.dumps({"restore_controls": summary.as_dict()}, sort_keys=True))

    def handle(self, *args: Any, **options: Any) -> None:
        store = restore_control_store()
        # Closed first, so that a replay that fails leaves nobody signed in on restored access.
        held = hold_unproven_accounts(now=timezone.now()) if options["fail_closed"] else None
        try:
            summary = replay_restore_controls(now=timezone.now(), store=store)
        except Exception as exc:
            if held is not None:
                self._report(held)
            # The error itself may quote a copy's content, which belongs in no log.
            raise CommandError(f"The controls could not be replayed ({type(exc).__name__}).") from None
        summary.accounts_held += held.accounts_held if held is not None else 0
        self._report(summary)
        if store is None:
            unknown = "No store outside the database is set, so changes made after the backup are unknown."
            if held is not None:
                raise CommandError(unknown)
            self.stderr.write(unknown)
        elif not summary.source_is_complete:
            raise CommandError(
                "The store is empty or lacks controls this database has, so it is older than the backup. "
                "Its controls were applied; run this again with a newer copy."
            )
