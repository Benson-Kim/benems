"""Verify a downloaded copy of the audit bucket. Uses no network and no database."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.detection.domain.audit_batch import KEY_PREFIX, verify_batches
from apps.detection.services.signing import verifier
from apps.platform.services.durable_store import FileStore


class Command(BaseCommand):
    help = "Verify signed audit batches from a local directory."
    requires_system_checks: tuple[str, ...] = ()

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("directory", type=Path, help="A copy of the bucket, keeping its folder names.")
        parser.add_argument(
            "--public-key", type=Path, action="append", required=True, help="PEM file; repeat after a key change."
        )
        parser.add_argument(
            "--expect-head",
            action="append",
            default=[],
            help="Hash of the newest event that must be included; repeat for one from an earlier report.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        directory: Path = options["directory"]
        if not directory.is_dir():
            raise CommandError(f"{directory} is not a directory.")
        store = FileStore(directory)
        try:
            verify = verifier(path.read_bytes() for path in options["public_key"])
        except (OSError, ValueError) as exc:
            raise CommandError(f"Unusable public key: {exc}") from None
        objects = ((key, store.read(key)) for key in store.keys(KEY_PREFIX))
        report = verify_batches(objects, verify, expected_heads=options["expect_head"])
        self.stdout.write(json.dumps({"intact": report.intact, **asdict(report)}, sort_keys=True))
        if not report.intact:
            raise CommandError("The audit batches did not verify.")
        if not options["expect_head"]:
            self.stderr.write("Without --expect-head this does not show whether newer batches are missing.")
