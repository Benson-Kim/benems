# Samples for `semgrep --test`: each "ruleid" line must be flagged on the next line, each "ok" must not.
# Never imported or run.
import json
import marshal
import os
import pickle

import httpx
import requests
import ssl
import yaml
from allauth.account.decorators import reauthentication_required
from allauth.account.internal.flows.reauthentication import did_recently_reauthenticate
from allauth.headless.constants import Client
from django.db import connection
from django.db.models import RawSQL
from django.db.models.expressions import RawSQL as AliasedRawSQL
from django.utils import safestring
from django.utils.safestring import mark_safe
from django.views.decorators.csrf import csrf_exempt


# ruleid: benems-no-csrf-exempt
@csrf_exempt
def exempt_view(request):
    return None


def views(request, view):
    # ruleid: benems-no-csrf-exempt
    view.csrf_exempt = True
    # ruleid: benems-no-csrf-exempt
    request._dont_enforce_csrf_checks = True
    # ruleid: benems-no-csrf-exempt
    setattr(view, "csrf_exempt", True)
    # ruleid: benems-no-csrf-exempt
    setattr(request, "_dont_enforce_csrf_checks", True)


# ruleid: benems-keep-csrf-middleware
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware"]
# ok: benems-keep-csrf-middleware
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.middleware.csrf.CsrfViewMiddleware"]
# ruleid: benems-keep-csrf-middleware
MIDDLEWARE.remove("django.middleware.csrf.CsrfViewMiddleware")

# ruleid: benems-no-cross-origin
INSTALLED_APPS = ["corsheaders"]


def headers(request, response):
    # ruleid: benems-no-cross-origin
    response["Access-Control-Allow-Origin"] = "*"
    # ruleid: benems-no-trust-actor-header
    return request.META["HTTP_X_ACTOR_ID"]



# ruleid: benems-browser-auth-client-only
HEADLESS_CLIENTS = ("browser", "app")
# ok: benems-browser-auth-client-only
HEADLESS_CLIENTS = ("browser",)
# ruleid: benems-browser-auth-client-only
APP_CLIENT = Client.APP


def queries(Model, queryset, value):
    # ruleid: benems-no-raw-sql-escapes
    queryset.extra(where=["1=1"])
    # ruleid: benems-no-raw-sql-escapes, benems-scholarship-views-never-query
    Model.objects.raw("SELECT 1")
    # ruleid: benems-no-raw-sql-escapes
    Model.archive.raw("SELECT 1")
    # ruleid: benems-no-raw-sql-escapes
    RawSQL("1", [])
    # ruleid: benems-no-raw-sql-escapes
    AliasedRawSQL("1", [])
    with connection.cursor() as cursor:
        # ok: benems-sql-text-is-a-literal
        cursor.execute("SELECT %s", [value])
        # ruleid: benems-sql-text-is-a-literal
        cursor.execute(f"SELECT {value}")
        # ruleid: benems-sql-text-is-a-literal
        cursor.execute("SELECT " + value)
        # ruleid: benems-sql-text-is-a-literal
        cursor.execute("SELECT %s" % value)
        # ruleid: benems-sql-text-is-a-literal
        cursor.execute("SELECT {}".format(value))
        # ruleid: benems-sql-text-is-a-literal
        cursor.execute(query=f"SELECT {value}")
        # ruleid: benems-sql-text-is-a-literal
        cursor.executemany(f"SELECT {value}", [])
        # ruleid: benems-sql-text-is-a-literal
        cursor.callproc(value)
        statement = "SELECT " + value
        # ruleid: benems-sql-text-is-a-literal
        cursor.execute(statement, [])
        # ok: benems-sql-text-is-a-literal
        cursor.executemany("SELECT %s", [[value]])


def deserialize(data):
    # ruleid: benems-no-unsafe-deserialization
    pickle.loads(data)
    # ruleid: benems-no-unsafe-deserialization
    marshal.loads(data)
    # ruleid: benems-no-unsafe-deserialization
    yaml.unsafe_load(data)
    # ruleid: benems-no-unsafe-deserialization
    yaml.full_load(data)
    # ruleid: benems-no-unsafe-deserialization
    yaml.load(data, Loader=yaml.FullLoader)
    # ok: benems-no-unsafe-deserialization
    yaml.load(data, Loader=yaml.SafeLoader)
    # ok: benems-no-unsafe-deserialization
    yaml.safe_load(data)


# ruleid: benems-no-pickle-serializer
SESSION_SERIALIZER = "django.contrib.sessions.serializers.PickleSerializer"


def html(text):
    # ruleid: benems-no-mark-safe
    mark_safe(text)
    # ruleid: benems-no-mark-safe
    safestring.mark_safe(text)
    # ruleid: benems-no-safe-string
    safestring.SafeString(text)


# ruleid: benems-no-debug-outside-local
DEBUG = True
# ok: benems-no-debug-outside-local
DEBUG = False

# ruleid: benems-no-wildcard-allowed-hosts
ALLOWED_HOSTS = ["*"]
# ok: benems-no-wildcard-allowed-hosts
ALLOWED_HOSTS = ["benems.example"]

# ruleid: benems-no-secret-fallback
SECRET_KEY = os.environ.get("BENEMS_SECRET_KEY", "insecure-default")
# ok: benems-no-secret-fallback
SECRET_KEY = os.environ.get("BENEMS_SECRET_KEY", "")
# ok: benems-no-secret-fallback
SECRET_KEY = os.environ.get("BENEMS_SECRET_KEY", None)
# ruleid: benems-no-secret-fallback
SECRET_KEY = os.environ.get("BENEMS_SECRET_KEY") or "insecure-default"
# ruleid: benems-no-secret-fallback
SECRET_KEY = os.getenv("BENEMS_SECRET_KEY", default="insecure-default")
# ruleid: benems-no-secret-fallback
SECRET_KEY = os.environ.get("BENEMS_SECRET_KEY", DEBUG_KEY)
# ruleid: benems-no-secret-fallback
os.environ.setdefault("BENEMS_SECRET_KEY", "insecure-default")
# ok: benems-no-secret-fallback
REGION = os.environ.get("AWS_REGION", "eu-west-1")


def outbound(url):
    # ruleid: benems-no-tls-verification-off
    requests.get(url, verify=False)
    # ruleid: benems-no-tls-verification-off
    httpx.Client(verify=False)
    session = requests.Session()
    # ruleid: benems-no-tls-verification-off
    session.verify = False
    # ruleid: benems-no-tls-verification-off
    session.get(url, verify=False)
    # ruleid: benems-no-tls-verification-off
    options = {"timeout": 5, "verify": False}
    context = ssl.create_default_context()
    # ruleid: benems-no-tls-verification-off
    context.check_hostname = False
    # ruleid: benems-no-tls-verification-off
    context.verify_mode = ssl.CERT_NONE
    # ruleid: benems-no-tls-verification-off
    ssl._create_unverified_context()
    # ok: benems-no-tls-verification-off
    requests.get(url, timeout=5)


def writes(Model, request):
    # ruleid: benems-no-request-mass-assignment, benems-scholarship-views-never-query
    Model.objects.create(**request.POST)
    # ruleid: benems-no-request-mass-assignment, benems-scholarship-views-never-query
    Model.objects.filter(pk=1).update(**json.loads(request.body))
    # ok: benems-no-request-mass-assignment
    # ruleid: benems-scholarship-views-never-query
    Model.objects.create(name=request.POST["name"])
    data = json.loads(request.body)
    # ruleid: benems-no-request-mass-assignment, benems-scholarship-views-never-query
    Model.objects.create(**data)
    # ruleid: benems-no-request-mass-assignment
    Model(**data)
    # ruleid: benems-no-request-mass-assignment, benems-scholarship-views-never-query
    Model.objects.update_or_create(pk=1, **{**data})
    # ruleid: benems-scholarship-views-never-query
    row = Model.objects.get(pk=1)
    for name, value in data.items():
        # ruleid: benems-no-request-mass-assignment
        setattr(row, name, value)
    body = Schema.model_validate_json(request.body)
    # ok: benems-no-request-mass-assignment
    # ruleid: benems-scholarship-views-never-query
    Model.objects.create(**body.model_dump())


def settings_for_the_connection(cursor, actor):
    # ruleid: benems-no-session-scoped-actor
    cursor.execute("SELECT set_config('app.actor_id', %s, false)", [actor])
    # ruleid: benems-no-session-scoped-actor
    cursor.execute("SELECT set_config('app.actor_id', %s, %s)", [actor, False])
    # ruleid: benems-no-session-scoped-actor
    cursor.execute("SET app.is_system = 'on'")
    # ok: benems-no-session-scoped-actor
    cursor.execute("SELECT set_config('app.actor_id', %s, true)", [actor])


# ruleid: benems-no-disabled-database-guards
FORWARD_SQL = ["ALTER TABLE identity_appuser DISABLE ROW LEVEL SECURITY"]
# ok: benems-no-disabled-database-guards
REVERSE_SQL = ["ALTER TABLE identity_appuser DISABLE ROW LEVEL SECURITY"]


def forward(schema_editor):
    # ruleid: benems-no-disabled-database-guards
    schema_editor.execute("ALTER TABLE identity_appuser NO FORCE ROW LEVEL SECURITY")
    # ruleid: benems-no-disabled-database-guards
    schema_editor.execute("ALTER TABLE identity_appuser DISABLE TRIGGER ALL")
    # ruleid: benems-no-disabled-database-guards
    schema_editor.execute("DROP POLICY IF EXISTS identity_appuser_read ON identity_appuser")
    # ruleid: benems-no-disabled-database-guards
    schema_editor.execute("DROP TRIGGER identity_appuser_guard ON identity_appuser")
    # ok: benems-no-disabled-database-guards
    schema_editor.execute("ALTER POLICY identity_appuser_read ON identity_appuser USING (app_is_system())")


def reverse(schema_editor):
    # ok: benems-no-disabled-database-guards
    schema_editor.execute("ALTER TABLE identity_appuser DISABLE ROW LEVEL SECURITY")
    # ok: benems-no-disabled-database-guards
    schema_editor.execute("DROP POLICY IF EXISTS identity_appuser_read ON identity_appuser")


def guard_sql(table):
    # ok: benems-no-disabled-database-guards
    reverse = [f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}"]
    return reverse


# ruleid: benems-no-password-only-step-up
@reauthentication_required
def change_grant(request, record):
    # ruleid: benems-no-password-only-step-up
    if did_recently_reauthenticate(request):
        return True
    # ruleid: benems-no-password-only-step-up
    if record["method"] == "password":
        return True
    # ruleid: benems-no-password-only-step-up
    if record.get("method") in {"mfa", "password"}:
        return True
    # ok: benems-no-password-only-step-up
    return record.get("method") == "mfa"


def clear_up(user, session: UserSession, tombstone: RestoreTombstone, cursor):
    # ruleid: benems-no-deleted-evidence, benems-scholarship-views-never-query
    AuditEvent.objects.all().delete()
    # ruleid: benems-no-deleted-evidence, benems-scholarship-views-never-query
    UserSession.objects.filter(user=user).exclude(pk=session.pk).delete()
    # ruleid: benems-no-deleted-evidence
    session.delete()
    # ruleid: benems-no-deleted-evidence
    cursor.execute("DELETE FROM platform_auditevent")
    # ruleid: benems-no-deleted-evidence, benems-scholarship-views-never-query
    RestoreTombstone.objects.filter(replayed_at__isnull=False).delete()
    # ruleid: benems-no-deleted-evidence
    tombstone.delete()
    # ruleid: benems-no-deleted-evidence
    cursor.execute("TRUNCATE platform_restoretombstone")
    # ok: benems-no-deleted-evidence
    # ruleid: benems-scholarship-views-never-query
    Draft.objects.filter(user=user).delete()


def scholarship_view(application, service):
    # ruleid: benems-scholarship-views-never-query
    list(application.objects.all())
    # ruleid: benems-scholarship-api-never-sets-state
    application.state = "APPROVED"
    # ruleid: benems-scholarship-portal-stays-apart
    service.show(ScholarshipDecision)
    # ok: benems-scholarship-api-never-sets-state
    service.transition(application, state="APPROVED")


DEFINER_FUNCTIONS = [
    # ruleid: benems-definer-search-path
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$",
    # ok: benems-definer-search-path
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$",
    # ruleid: benems-definer-search-path
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql SECURITY DEFINER AS $$",
    # ruleid: benems-definer-search-path
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$",
    # ruleid: benems-definer-search-path
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp, public AS $$",
    # ruleid: benems-definer-search-path
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, other AS $$",
    # ruleid: benems-definer-search-path
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp, x AS $$",
]
RAISED_RIGHTS = [
    # ruleid: benems-no-raised-rights-in-stable-function
    "CREATE FUNCTION f() RETURNS int LANGUAGE plpgsql STABLE AS $$ PERFORM set_config('app.is_system', 'on', true);",
    # ok: benems-no-raised-rights-in-stable-function
    "CREATE FUNCTION f() RETURNS trigger LANGUAGE plpgsql AS $$ PERFORM set_config('app.is_system', 'on', true);",
    # ok: benems-no-raised-rights-in-stable-function
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql STABLE AS $$ SELECT 1 $$",
]
REVERSE_SQL = [
    # ok: benems-no-raised-rights-in-stable-function
    "CREATE FUNCTION f() RETURNS int LANGUAGE plpgsql STABLE AS $$ PERFORM set_config('app.is_system', 'on', true);",
]
