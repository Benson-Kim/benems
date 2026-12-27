"""Create the first System Admin. The password comes from KH_BOOTSTRAP_ADMIN_PASSWORD or stdin."""

from __future__ import annotations

import getpass
import os
import sys
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.identity.services.bootstrap import bootstrap_admin
from apps.platform.domain.errors import DomainError

ENV_VAR_NAME = "KH_BOOTSTRAP_ADMIN_PASSWORD"


def _read_password(stdin_flag: bool) -> str:
    from_env = os.environ.get(ENV_VAR_NAME, "")
    if from_env:
        return from_env
    if stdin_flag or not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Password (again): "):
        raise CommandError("The passwords do not match.")
    return first


class Command(BaseCommand):
    help = "Idempotently create the first System Admin with an organization-wide grant; MFA enrolment is required."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True)
        parser.add_argument("--password-stdin", action="store_true", help="Read the password from stdin.")
        parser.add_argument(
            "--safeguarding",
            action="store_true",
            help="Also give this administrator safeguarding clearance, needed to approve the first focal point.",
        )
        parser.add_argument(
            "--retire-administrators",
            action="store_true",
            help="End the role of every other System Admin first. Only when none of them can sign in any more, or none "
            "has safeguarding clearance.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        email: str = options["email"]
        try:
            result = bootstrap_admin(
                email,
                _read_password(options["password_stdin"]),
                now=timezone.now(),
                safeguarding=options["safeguarding"],
                retire_others=options["retire_administrators"],
            )
        except DomainError as exc:
            raise CommandError(exc.message) from None
        if result.created_user:
            self.stdout.write(
                self.style.SUCCESS(f"Created System Admin {result.user.email}; MFA enrolment is required.")
            )
        elif result.created_grant:
            self.stdout.write(self.style.SUCCESS(f"Granted System Admin to existing account {result.user.email}."))
        elif not result.granted_safeguarding:
            self.stdout.write(f"{result.user.email} is already a System Admin; nothing changed.")
        if result.granted_safeguarding:
            self.stdout.write(self.style.SUCCESS(f"{result.user.email} now has safeguarding clearance."))
