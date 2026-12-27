"""Serves the port that the media server alone reaches. The public server never serves these paths."""

import os

from django.core.wsgi import get_wsgi_application

from apps.platform.services.database_role import check_before_serving

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

# Loads the settings and the apps. The application it returns, with every public path, is left unused.
get_wsgi_application()
check_before_serving()

from apps.calls.api.internal import application  # noqa: E402 (needs the apps loaded)

__all__ = ["application"]
