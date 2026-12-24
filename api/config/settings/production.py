from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import CONTENT_SECURITY_POLICY as BASE_CONTENT_SECURITY_POLICY
from .env import (
    PRODUCTION_DATABASE_ENGINE,
    database,
    encrypted_sslmode,
    exact_hosts,
    https_origins,
    optional_int,
    required,
    validated_fernet_keys,
    validated_secret_key,
)

DEBUG = False
ENVIRONMENT_NAME = required("ENVIRONMENT_NAME")
SECRET_KEY = validated_secret_key("BENEMS_SECRET_KEY")
# Newest key first; older keys stay listed only until stored MFA secrets are re-encrypted.
MFA_ENCRYPTION_KEYS = validated_fernet_keys("MFA_ENCRYPTION_KEY")
OUTBOX_ENCRYPTION_KEYS = validated_fernet_keys("OUTBOX_ENCRYPTION_KEY")
if set(MFA_ENCRYPTION_KEYS) & set(OUTBOX_ENCRYPTION_KEYS):
    raise ImproperlyConfigured("MFA_ENCRYPTION_KEY and OUTBOX_ENCRYPTION_KEY must not share a key.")
ALLOWED_HOSTS = exact_hosts("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = https_origins("CSRF_TRUSTED_ORIGINS")
AWS_REGION = required("AWS_REGION")
BACKUP_BUCKET = required("BACKUP_BUCKET")
SES_FROM_ADDRESS = required("SES_FROM_ADDRESS")
DEFAULT_FROM_EMAIL = SES_FROM_ADDRESS
SERVER_EMAIL = SES_FROM_ADDRESS
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = f"email-smtp.{AWS_REGION}.amazonaws.com"
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_HOST_USER = required("SES_SMTP_USERNAME")
EMAIL_HOST_PASSWORD = required("SES_SMTP_PASSWORD")

DATABASES = database(required("DATABASE_URL"))
if DATABASES.get("default", {}).get("ENGINE") != PRODUCTION_DATABASE_ENGINE:
    raise ImproperlyConfigured("Production DATABASE_URL must use the production database engine.")
_database_options = DATABASES["default"].setdefault("OPTIONS", {})
_database_options["sslmode"] = encrypted_sslmode(_database_options.get("sslmode"))

# Shared by every worker, so sign-in rate limits and TOTP replay protection hold across workers.
# The table is created by the platform migrations.
CACHES = {
    "default": {
        "BACKEND": "apps.platform.services.shared_cache.SharedCache",
        "LOCATION": "platform_cache",
        # The default of 300 entries would let a flood of sign-ins evict the counters that limit it.
        "OPTIONS": {"MAX_ENTRIES": 100_000, "CULL_FREQUENCY": 10},
    }
}

# Trust X-Forwarded-Proto ONLY behind a reverse proxy/ALB that strips client-supplied headers
# and routes to Gunicorn on a private loopback/VPC interface.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Production always runs behind the proxy above. Without a proxy count every client shares the
# proxy's address, so one attacker's failed sign-ins would rate-limit every user.
TRUSTED_PROXY_COUNT = optional_int("TRUSTED_PROXY_COUNT", 0)
if TRUSTED_PROXY_COUNT < 1:
    raise ImproperlyConfigured("Environment variable TRUSTED_PROXY_COUNT must be at least 1 in production.")
ALLAUTH_TRUSTED_PROXY_COUNT = TRUSTED_PROXY_COUNT
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^health/$", r"^health/live$", r"^health/ready$"]
SECURE_HSTS_SECONDS = 31536000
# includeSubDomains and preload wait until the production domain and its subdomains are known.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

# RFC 6265bis __Host- prefix prevents subdomain cookie tossing (requires Secure, Path=/, no Domain).
SESSION_COOKIE_NAME = "__Host-kh_session"
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_PATH = "/"
SESSION_COOKIE_DOMAIN = None
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

CSRF_COOKIE_NAME = "__Host-kh_csrftoken"
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_PATH = "/"
CSRF_COOKIE_DOMAIN = None

# Uploads use local file storage until private encrypted S3 storage with malware scanning is in place.
CONTENT_SECURITY_POLICY = {
    **BASE_CONTENT_SECURITY_POLICY,
    "upgrade-insecure-requests": (),
}

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
