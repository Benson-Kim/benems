import os
from pathlib import Path

from .env import optional_flag, optional_int, rtc_sources

BASE_DIR = Path(__file__).resolve().parents[2]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.sites",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.mfa",
    "allauth.headless",
    "apps.platform",
    "apps.identity",
    "apps.filestore",
    "apps.documents",
    "apps.exports",
    "apps.publications",
    "apps.detection",
    "apps.imports",
    "apps.retention",
    "apps.schools",
    "apps.beneficiaries",
    "apps.education",
    "apps.messaging",
    "apps.calls",
    "apps.scholarships",
    "apps.teams",
    "apps.missions",
    "apps.finance",
    "apps.workspaces",
    "apps.surveys",
    "apps.donors",
]

# Order matters: the request id comes first so every log line and error carries it, the header
# middleware wraps everything after it so early refusals carry the headers too, session checks run
# right after authentication, and the RLS scope is set last, from request.user only.
MIDDLEWARE = [
    "apps.platform.http.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "apps.platform.http.middleware.SecurityHeadersMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.middleware.ContentSecurityPolicyMiddleware",
    "apps.platform.http.middleware.ApiBodyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "apps.platform.http.middleware.SessionSecurityMiddleware",
    "apps.platform.http.middleware.ApiExceptionMiddleware",
    "apps.platform.http.middleware.RlsRequestScopeMiddleware",
    "apps.identity.http.compartment.CompartmentContextMiddleware",
    # Innermost, so it sees a refused read once the view's transactions have ended.
    "apps.detection.middleware.ContainmentMiddleware",
]

AUTH_USER_MODEL = "identity.AppUser"
SITE_ID = 1
AUTHENTICATION_BACKENDS = [
    "apps.identity.accounts.AccountBackend",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
            ],
        },
    },
]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Africa/Nairobi"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Production prefixes the session and CSRF cookie names with __Host-.
SESSION_ENGINE = "apps.platform.services.session_store"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_SERIALIZER = "django.contrib.sessions.serializers.JSONSerializer"
# Outer cookie ceiling only. SessionSecurityMiddleware and UserSession enforce the tiered limits:
# privileged 20 min idle / 8 h absolute, standard 1 h idle / 24 h absolute.
SESSION_COOKIE_AGE = 86400
SESSION_SAVE_EVERY_REQUEST = False
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_HEADER_NAME = "HTTP_X_CSRFTOKEN"
CSRF_FAILURE_VIEW = "apps.platform.http.errors.csrf_failure"
PASSWORD_RESET_TIMEOUT = 1800
# Set only where mail leaves through the provider or files live in the object store.
AWS_REGION = ""

# Number of reverse proxies (ALB, CloudFront) in front of Gunicorn that append to X-Forwarded-For.
TRUSTED_PROXY_COUNT = optional_int("TRUSTED_PROXY_COUNT", 0)
ALLAUTH_TRUSTED_PROXY_COUNT = TRUSTED_PROXY_COUNT

# Browser client only. The "app" client's token routes skip CSRF, so it must never be listed here.
HEADLESS_ONLY = True
HEADLESS_CLIENTS = ("browser",)
HEADLESS_TOKEN_STRATEGY = "allauth.headless.tokens.strategies.sessions.SessionTokenStrategy"  # noqa: S105 (class path)
HEADLESS_SERVE_SPECIFICATION = False
# Links in emails point at the web app on the same origin. Keys and tokens go in the fragment, which
# browsers never send, so they stay out of server and proxy logs.
HEADLESS_FRONTEND_URLS = {
    "account_confirm_email": "/account/verify-email#key={key}",
    "account_reset_password": "/account/password/reset",
    "account_reset_password_from_key": "/account/password/reset#key={key}",
    "account_signup": "/login",
}
INVITATION_FRONTEND_URL = "/invite#token={token}"

ACCOUNT_ADAPTER = "apps.identity.accounts.BenemsAccountAdapter"
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_ENABLED = False
ACCOUNT_SIGNUP_FIELDS = ["email*"]
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_EMAIL_SUBJECT_PREFIX = ""
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_PREVENT_ENUMERATION = "strict"
# Anyone can have a mail sent to any address, so a network gets only so many a day. The answer is the same for every
# address. An address has no limit of its own for the day: a stranger could use it up and keep its owner out.
ACCOUNT_RATE_LIMITS = {"reset_password": "20/m/ip,100/d/ip,5/m/key"}
ACCOUNT_REAUTHENTICATION_REQUIRED = True
ACCOUNT_REAUTHENTICATION_TIMEOUT = 300
ACCOUNT_REAUTHENTICATION_METHODS = ("password", "mfa")
ACCOUNT_LOGIN_ON_PASSWORD_RESET = False
ACCOUNT_PASSWORD_RESET_TOKEN_GENERATOR = "apps.identity.password_reset.OpenAccountTokenGenerator"  # noqa: S105 (class path)

MFA_ADAPTER = "apps.identity.accounts.BenemsMFAAdapter"
MFA_SUPPORTED_TYPES = ["webauthn", "totp", "recovery_codes"]
MFA_WEBAUTHN_USER_VERIFICATION = "required"
MFA_PASSKEY_LOGIN_ENABLED = True
MFA_TOTP_TOLERANCE = 0
MFA_TOTP_ISSUER = "KenyaHELP BeneMS"
MFA_RECOVERY_CODES_SHOW_ONCE = True
MFA_REAUTHENTICATION_REQUIRED = True

# Request size caps, so an oversized body cannot exhaust memory.
DATA_UPLOAD_MAX_MEMORY_SIZE = 2_621_440  # 2.5 MiB
FILE_UPLOAD_MAX_MEMORY_SIZE = 2_621_440  # 2.5 MiB
DATA_UPLOAD_MAX_NUMBER_FIELDS = 250

# Private files: "local" keeps them on this machine, "s3" in private buckets, one for each storage area.
FILE_STORAGE_BACKEND = "local"
QUARANTINE_BUCKET = ""
CLEAN_BUCKET = ""
EXPORTS_BUCKET = ""
E2EE_BUCKET = ""
SAFEGUARDING_EVIDENCE_BUCKET = ""
CALL_RECORDINGS_BUCKET = ""
DOCUMENTS_KMS_KEY_ID = ""
SAFEGUARDING_KMS_KEY_ID = ""
CALL_RECORDINGS_KMS_KEY_ID = ""
# Signs the archives handed to authorities outside.
SAFEGUARDING_SIGNING_KEY_ID = os.environ.get("SAFEGUARDING_SIGNING_KEY_ID", "").strip()
FILE_STORAGE_LOCAL_ROOT = BASE_DIR / "private-files"
# "network" asks a scanning daemon; "marker" gives predictable verdicts and works in development and tests only.
MALWARE_SCANNER = "marker"
MALWARE_SCANNER_HOST = ""
MALWARE_SCANNER_PORT = 3310

# The media server that carries calls. Without its address there are no calls.
MEDIA_API_URL = ""
MEDIA_API_KEY = ""
MEDIA_API_SECRET = ""
# Where browsers reach it.
RTC_HOST = "rtc.localhost"
# Board meetings only, and off until an operator says so here.
ENABLE_GOVERNANCE_RECORDING = optional_flag("ENABLE_GOVERNANCE_RECORDING")
# Protected calls, which two vetted adults watch over. Off unless an operator says so here.
ENABLE_CALLS_WITH_MINORS = optional_flag("ENABLE_CALLS_WITH_MINORS")
# Turns off cameras and shared screens in every call, for when carrying them costs too much.
CALLS_TURN_AUDIO_ONLY = optional_flag("CALLS_TURN_AUDIO_ONLY")

X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
# Other sites learn nothing, while same-origin requests keep the Origin and Referer the CSRF check reads.
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

# Decisions stay closed until the organization ratifies its scholarship policy and an operator says so here.
SCHOLARSHIP_DECISIONS_ENABLED = optional_flag("SCHOLARSHIP_DECISIONS_ENABLED")

# Strict CSP, emitted on every response by config.middleware.ContentSecurityPolicyMiddleware.
CONTENT_SECURITY_POLICY: dict[str, tuple[str, ...]] = {
    "default-src": ("'self'",),
    "script-src": ("'self'",),
    "worker-src": ("'self'",),
    "media-src": ("'self'", "blob:"),
    "img-src": ("'self'", "blob:"),
    "font-src": ("'self'",),
    "style-src": ("'self'",),
    "style-src-attr": ("'none'",),
    "connect-src": ("'self'", *rtc_sources(RTC_HOST)),
    "frame-src": ("'none'",),
    "frame-ancestors": ("'none'",),
    "base-uri": ("'none'",),
    "form-action": ("'self'",),
    "object-src": ("'none'",),
    # Text reaches a script only through the interface's one policy, and HTML through none.
    "require-trusted-types-for": ("'script'",),
    "trusted-types": ("benems-ui",),
}

# Distinct sensitive records a person may read in any hour and any 24 hours before confirming their
# identity again. Someone with several roles gets the highest. An hour must allow a full page of 100.
SENSITIVE_READ_LIMITS = {
    "default": {"hour": 100, "day": 300},
    "Records steward": {"hour": 300, "day": 1200},
    "Leadership coordinator": {"hour": 200, "day": 800},
    "Scholarship coordinator": {"hour": 200, "day": 800},
    "School liaison": {"hour": 200, "day": 600},
    "Safeguarding focal point": {"hour": 100, "day": 400},
    "System Admin": {"hour": 200, "day": 600},
}

# The only names an import may give as its source. Renaming one orphans the keys already imported under it.
IMPORT_SOURCES = ("legacy-beneficiaries", "school-register")

# Where open connections hear of changes. Empty means they ask the API instead.
LIVE_SIGNALS_URL = os.environ.get("LIVE_SIGNALS_URL", "").strip()

# Restore controls are copied to a bucket in the backup account, or to a directory on a development machine.
RESTORE_CONTROL_BUCKET = ""
RESTORE_CONTROL_DIRECTORY = os.environ.get("RESTORE_CONTROL_DIRECTORY", "")
# Used only by the task that ships audit batches.
AUDIT_WORM_BUCKET = os.environ.get("AUDIT_WORM_BUCKET", "").strip()
AUDIT_SIGNING_KEY_ID = os.environ.get("AUDIT_SIGNING_KEY_ID", "").strip()
# The bucket refuses a shorter lock than its own. Never below seven years, all counted as leap years.
AUDIT_RETENTION_DAYS = optional_int("AUDIT_RETENTION_DAYS", default=7 * 366, min_value=7 * 366)

# Structured stdout/stderr logging so production 500s and security events are never dropped.
# On where code is written and tested; see apps.platform.services.lock_order.
CHECK_LOCK_ORDER = False
# On where real records are; see apps.platform.services.database_role.
REQUIRE_BOUND_DATABASE_ROLE = False

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_id": {"()": "apps.platform.http.request_id.RequestIdLogFilter"},
    },
    "formatters": {
        "json": {"()": "apps.platform.http.log_format.JsonLogFormatter"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["request_id"],
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "django.security": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
