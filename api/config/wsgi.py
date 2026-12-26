import os

from django.core.wsgi import get_wsgi_application

from apps.platform.services.database_role import check_before_serving

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

application = get_wsgi_application()
check_before_serving()
