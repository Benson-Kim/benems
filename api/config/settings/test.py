import os

from .base import *  # noqa: F403
from .env import database, derived_local_fernet_key, derived_local_secret

DEBUG = False
ENVIRONMENT_NAME = "test"
SECRET_KEY = derived_local_secret("test")
MFA_ENCRYPTION_KEYS = [derived_local_fernet_key("test")]
ALLOWED_HOSTS = ["testserver"]
# Without DATABASE_URL, unit tests run on in-memory SQLite. PostgreSQL-only RLS and WORM tests are
# marked @pytest.mark.postgres and skip unless connection.vendor == "postgresql".
DATABASES = database(os.environ.get("DATABASE_URL")) or {
    "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
