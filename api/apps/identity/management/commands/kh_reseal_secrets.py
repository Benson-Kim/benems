"""Re-encrypt stored MFA secrets and sealed invitation tokens under the newest key in MFA_ENCRYPTION_KEYS.

Run after adding a new key at the front of the list; once it reports success, the older keys can be
removed. A value that no listed key can decrypt stops the run and nothing is changed.
"""

from __future__ import annotations

import json
from typing import Any

from cryptography.fernet import InvalidToken
from django.core.management.base import BaseCommand, CommandError

from apps.identity.services.key_rotation import reseal_stored_secrets


class Command(BaseCommand):
    help = "Re-encrypt stored secrets under the newest MFA encryption key."

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            summary = reseal_stored_secrets()
        except InvalidToken:
            raise CommandError("A stored value cannot be decrypted with any listed key; nothing was changed.") from None
        self.stdout.write(
            json.dumps(
                {"resealed": {"authenticators": summary.authenticators, "outbox_messages": summary.outbox_messages}}
            )
        )
