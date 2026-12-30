import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import CONTENT_SECURITY_POLICY as BASE_CONTENT_SECURITY_POLICY
from .env import (
    PRODUCTION_DATABASE_ENGINE,
    database,
    encrypted_sslmode,
    exact_hosts,
    https_origins,
    media_server,
    optional_flag,
    optional_int,
    own_address,
    required,
    rtc_host,
    rtc_sources,
    validated_fernet_keys,
    validated_franking_keys,
    validated_secret_key,
)

DEBUG = False
ENVIRONMENT_NAME = required("ENVIRONMENT_NAME")
SECRET_KEY = validated_secret_key("BENEMS_SECRET_KEY")
# Newest key first; older keys stay listed only until stored MFA secrets are re-encrypted.
MFA_ENCRYPTION_KEYS = validated_fernet_keys("MFA_ENCRYPTION_KEY")
OUTBOX_ENCRYPTION_KEYS = validated_fernet_keys("OUTBOX_ENCRYPTION_KEY")
# Newest key first. An old one must stay for good: what it digested is not stored, so it cannot be done again.
SOURCE_KEY_DIGEST_KEYS = validated_fernet_keys("SOURCE_KEY_DIGEST_KEY")
if set(MFA_ENCRYPTION_KEYS) & set(OUTBOX_ENCRYPTION_KEYS):
    raise ImproperlyConfigured("MFA_ENCRYPTION_KEY and OUTBOX_ENCRYPTION_KEY must not share a key.")
if set(SOURCE_KEY_DIGEST_KEYS) & {*MFA_ENCRYPTION_KEYS, *OUTBOX_ENCRYPTION_KEYS}:
    raise ImproperlyConfigured("SOURCE_KEY_DIGEST_KEY must not share a key with the encryption keys.")
ALLOWED_HOSTS = exact_hosts("ALLOWED_HOSTS")
# Load balancer health checks name the server by its own address. The load balancer must then forward only
# requests for the real host names.
if optional_flag("ALLOW_OWN_ADDRESS"):
    ALLOWED_HOSTS.append(own_address())
CSRF_TRUSTED_ORIGINS = https_origins("CSRF_TRUSTED_ORIGINS")
# Links in mail that no request asked for point here: the site's own name comes first in the list.
PUBLIC_ORIGIN = CSRF_TRUSTED_ORIGINS[0]
AWS_REGION = required("AWS_REGION")
# Without it a restore would silently undo revocations and erasures made since the backup.
RESTORE_CONTROL_BUCKET = required("RESTORE_CONTROL_BUCKET")
SES_FROM_ADDRESS = required("SES_FROM_ADDRESS")
DEFAULT_FROM_EMAIL = SES_FROM_ADDRESS
SERVER_EMAIL = SES_FROM_ADDRESS
EMAIL_BACKEND = "apps.platform.services.mail.ApiEmailBackend"

FILE_STORAGE_BACKEND = "s3"
QUARANTINE_BUCKET = required("QUARANTINE_BUCKET")
CLEAN_BUCKET = required("CLEAN_BUCKET")
EXPORTS_BUCKET = required("EXPORTS_BUCKET")
E2EE_BUCKET = required("E2EE_BUCKET")
SAFEGUARDING_EVIDENCE_BUCKET = required("SAFEGUARDING_EVIDENCE_BUCKET")
CHAT_FRANKING_KEYS = validated_franking_keys("CHAT_FRANKING_KEYS")
RTC_HOST = rtc_host("RTC_HOST", ALLOWED_HOSTS[0])
MEDIA_API_URL, MEDIA_API_KEY, MEDIA_API_SECRET = media_server("MEDIA_API_URL", "MEDIA_API_KEY", "MEDIA_API_SECRET")
ENABLE_CALLS_WITH_MINORS = optional_flag("ENABLE_CALLS_WITH_MINORS")
ENABLE_GOVERNANCE_RECORDING = optional_flag("ENABLE_GOVERNANCE_RECORDING")
if ENABLE_GOVERNANCE_RECORDING:
    CALL_RECORDINGS_BUCKET = required("CALL_RECORDINGS_BUCKET")
    CALL_RECORDINGS_KMS_KEY_ID = required("CALL_RECORDINGS_KMS_KEY_ID")
LIVE_SIGNALS_URL = os.environ.get("LIVE_SIGNALS_URL", "").strip()
if LIVE_SIGNALS_URL and not LIVE_SIGNALS_URL.startswith("valkeys://"):
    raise ImproperlyConfigured("LIVE_SIGNALS_URL must be a valkeys:// address: who is told what is private.")

DOCUMENTS_KMS_KEY_ID = required("DOCUMENTS_KMS_KEY_ID")
SAFEGUARDING_KMS_KEY_ID = required("SAFEGUARDING_KMS_KEY_ID")
# Without a host the worker gets no verdict, and no uploaded file is ever made available.
MALWARE_SCANNER = "network"
MALWARE_SCANNER_HOST = os.environ.get("MALWARE_SCANNER_HOST", "").strip()
MALWARE_SCANNER_PORT = optional_int("MALWARE_SCANNER_PORT", 3310, min_value=1)

DATABASES = database(required("DATABASE_URL"))
if DATABASES.get("default", {}).get("ENGINE") != PRODUCTION_DATABASE_ENGINE:
    raise ImproperlyConfigured("Production DATABASE_URL must use the production database engine.")
_database_options = DATABASES["default"].setdefault("OPTIONS", {})
encrypted_sslmode(_database_options.get("sslmode"))
# verify-full also checks the server's name, which the weaker modes do not. The image carries the region's
# certificate bundle at this path.
_database_options.update({"sslmode": "verify-full", "sslrootcert": required("DATABASE_CA_BUNDLE")})
REQUIRE_BOUND_DATABASE_ROLE = True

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

CONTENT_SECURITY_POLICY = {
    **BASE_CONTENT_SECURITY_POLICY,
    "connect-src": ("'self'", *rtc_sources(RTC_HOST)),
    "upgrade-insecure-requests": (),
}

STORAGES = {
    # The file system is read-only and vanishes with the task. Files go to their own buckets, never here.
    "default": {"BACKEND": "apps.platform.services.refusing_storage.RefusingStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
