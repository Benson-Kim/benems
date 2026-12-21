from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import CONTENT_SECURITY_POLICY as BASE_CONTENT_SECURITY_POLICY
from .env import database, required, required_list

DEBUG = False
ENVIRONMENT_NAME = required("ENVIRONMENT_NAME")
SECRET_KEY = required("DJANGO_SECRET_KEY")
MFA_ENCRYPTION_KEY = required("MFA_ENCRYPTION_KEY")
ALLOWED_HOSTS = required_list("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = required_list("CSRF_TRUSTED_ORIGINS")
AWS_REGION = required("AWS_REGION")
BACKUP_BUCKET = required("BACKUP_BUCKET")
SES_FROM_ADDRESS = required("SES_FROM_ADDRESS")

DATABASES = database(required("DATABASE_URL"))
if DATABASES.get("default", {}).get("ENGINE") != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Production DATABASE_URL must use the PostgreSQL backend.")
DATABASES["default"].setdefault("OPTIONS", {})["sslmode"] = "require"

# Trust X-Forwarded-Proto ONLY behind a reverse proxy/ALB that strips client-supplied headers
# and routes to Gunicorn on a private loopback/VPC interface.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^health/$"]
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

# Phase 3 replaces default FileSystemStorage with private encrypted S3 storage + malware scanning.
CONTENT_SECURITY_POLICY = {
    **BASE_CONTENT_SECURITY_POLICY,
    "upgrade-insecure-requests": (),
}

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
