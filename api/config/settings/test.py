import os

from .base import *  # noqa: F403
from .env import database

DEBUG = False
ENVIRONMENT_NAME = "test"
SECRET_KEY = "test-only"
ALLOWED_HOSTS = ["testserver"]
DATABASES = database(os.environ.get("DATABASE_URL"))
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
