import os

from .base import *  # noqa: F403
from .env import database, derived_local_bytes, derived_local_fernet_key, derived_local_secret

DEBUG = False
CHECK_LOCK_ORDER = True
ENVIRONMENT_NAME = "test"
SECRET_KEY = derived_local_secret("test")
MFA_ENCRYPTION_KEYS = [derived_local_fernet_key("test")]
OUTBOX_ENCRYPTION_KEYS = [derived_local_fernet_key("test", "outbox")]
SOURCE_KEY_DIGEST_KEYS = [derived_local_fernet_key("test", "source-key")]
CHAT_FRANKING_KEYS = {1: derived_local_bytes("test", "franking")}
MEDIA_API_KEY = "test"
MEDIA_API_SECRET = derived_local_secret("test-media")
ALLOWED_HOSTS = ["testserver"]
PUBLIC_ORIGIN = "https://benems.example"
# Without DATABASE_URL, unit tests run on an in-memory database. Row-level security and WORM tests are
# marked @pytest.mark.production_database and skip on engines without those features.
DATABASES = database(os.environ.get("DATABASE_URL")) or {
    "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
