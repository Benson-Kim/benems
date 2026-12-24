"""Re-encrypt stored MFA secrets and undelivered invitation tokens under the newest key of each key ring.

Run after adding a new key at the front of MFA_ENCRYPTION_KEY or OUTBOX_ENCRYPTION_KEY; once it reports
success, an older MFA key can be removed. Keep an older outbox key listed while any failed message might still
be sent again: only pending messages are re-encrypted.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from cryptography.fernet import InvalidToken
from django.core.management.base import BaseCommand, CommandError

from apps.identity.services.key_rotation import reseal_stored_secrets


class Command(BaseCommand):
    help = "Re-encrypt stored secrets under the newest encryption keys."

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            summary = reseal_stored_secrets()
        except InvalidToken:
            raise CommandError(
                "A stored value cannot be decrypted with any listed key. Keep every older key listed, "
                "correct the list and run this again."
            ) from None
        self.stdout.write(json.dumps({"resealed": asdict(summary)}))
