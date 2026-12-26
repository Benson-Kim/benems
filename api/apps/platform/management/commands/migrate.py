from typing import Any

from django.core.management.commands import migrate

from apps.platform.services.database_role import changing_tables


class Command(migrate.Command):
    def handle(self, *args: Any, **options: Any) -> None:
        with changing_tables():
            super().handle(*args, **options)
