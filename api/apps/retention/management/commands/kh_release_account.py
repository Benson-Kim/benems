"""Custodians reopen accounts at this terminal, for when nobody can sign in after a restore.

Each proves who they are with their password and an authenticator or recovery code. Name the first three
administrators as custodians and as accounts, and any two of them release the third.
"""

from __future__ import annotations

import getpass
import uuid
from typing import Any

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.identity.models import AppUser, normalize_email_address
from apps.platform.domain.errors import DomainError
from apps.retention.services.releases import confirm_custodian, release_at_terminal


def _ask(email: str) -> AppUser:
    password = getpass.getpass(f"Password for {email}: ")
    code = getpass.getpass(f"Authenticator or recovery code for {email}: ")
    return confirm_custodian(email, password, code)


def _ask_new_password(user: AppUser) -> str:
    password = getpass.getpass(f"New password for {user.email}: ")
    if getpass.getpass("The same again: ") != password:
        raise CommandError("The two passwords differ. Nothing was released.")
    if user.check_password(password):
        raise CommandError("Choose a password different from the old one. Nothing was released.")
    try:
        validate_password(password, user=user)
    except ValidationError as exc:
        raise CommandError(" ".join(exc.messages)) from None
    return password


class Command(BaseCommand):
    help = "Reopen closed accounts with at least two custodians present for each. All are released, or none."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--account", required=True, action="append", help="Email address of a closed account; repeat for more."
        )
        parser.add_argument(
            "--custodian", required=True, action="append", help="Email address of someone present; repeat for each."
        )
        parser.add_argument("--reason", required=True)
        parser.add_argument(
            "--after-review",
            action="store_true",
            help="Confirm that an account closed for a reason of its own was looked into.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        accounts = {normalize_email_address(email) for email in options["account"]}
        custodians = list(dict.fromkeys(normalize_email_address(email) for email in options["custodian"]))
        if len(custodians) < 2:
            raise CommandError("Name at least two different custodians.")
        try:
            present = [_ask(email) for email in custodians]
            new_passwords: dict[uuid.UUID, str] = {
                person.pk: _ask_new_password(person) for person in present if person.email in accounts
            }
            release_at_terminal(
                present,
                sorted(accounts),
                options["reason"],
                now=timezone.now(),
                after_review=options["after_review"],
                new_passwords=new_passwords,
            )
        except DomainError as exc:
            raise CommandError(exc.message) from None
        self.stdout.write(
            self.style.SUCCESS(
                f"{len(accounts)} account(s) open. {len(accounts) - len(new_passwords)} holder(s) who did not set a "
                "password here must set one by email."
            )
        )
