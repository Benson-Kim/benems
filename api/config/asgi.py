"""The service that keeps browsers' sockets open. It serves nothing else."""

import os

import django

from apps.platform.services.database_role import check_before_serving

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

django.setup(set_prefix=False)

from apps.messaging.socket.application import SocketApplication  # noqa: E402 (needs the settings loaded first)

application = SocketApplication()
check_before_serving()
