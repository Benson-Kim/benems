from .base import *  # noqa: F403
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
DATABASES["default"].setdefault("OPTIONS", {})["sslmode"] = "require"

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^health/"]
SECURE_HSTS_SECONDS = 31536000
# includeSubDomains and preload wait until the production domain and its subdomains are known.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
