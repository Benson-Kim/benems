import os

from .base import *  # noqa: F403
from .env import derived_local_bytes, derived_local_fernet_key, derived_local_secret, local_database

DEBUG = True
CHECK_LOCK_ORDER = True
ENVIRONMENT_NAME = "local"
SECRET_KEY = os.environ.get("BENEMS_SECRET_KEY", "").strip() or derived_local_secret("local")
MFA_ENCRYPTION_KEYS = [derived_local_fernet_key("local")]
OUTBOX_ENCRYPTION_KEYS = [derived_local_fernet_key("local", "outbox")]
SOURCE_KEY_DIGEST_KEYS = [derived_local_fernet_key("local", "source-key")]
CHAT_FRANKING_KEYS = {1: derived_local_bytes("local", "franking")}
MEDIA_API_URL = os.environ.get("MEDIA_API_URL", "").strip()
MEDIA_API_KEY = os.environ.get("MEDIA_API_KEY", "").strip() or "local"
MEDIA_API_SECRET = os.environ.get("MEDIA_API_SECRET", "").strip() or derived_local_secret("local-media")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
PUBLIC_ORIGIN = "http://localhost:5173"
DATABASES = local_database(os.environ.get("DATABASE_URL"))
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
