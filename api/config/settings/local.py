import os

from .base import *  # noqa: F403
from .env import database

DEBUG = True
ENVIRONMENT_NAME = "local"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip() or "local-development-only"
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
DATABASES = database(os.environ.get("DATABASE_URL"))
