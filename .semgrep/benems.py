# Samples for `semgrep --test`: each "ruleid" line must be flagged on the next line, each "ok" must not.
# Never imported or run.
import json
import marshal
import os
import pickle

import httpx
import requests
import yaml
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


# ruleid: benems-keep-csrf-middleware
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware"]
# ok: benems-keep-csrf-middleware
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.middleware.csrf.CsrfViewMiddleware"]

# ruleid: benems-browser-auth-client-only
HEADLESS_CLIENTS = ("browser", "app")
# ok: benems-browser-auth-client-only
HEADLESS_CLIENTS = ("browser",)
# ruleid: benems-browser-auth-client-only
APP_CLIENT = Client.APP


def queries(Model, queryset, value):
    # ruleid: benems-no-raw-sql-escapes
    queryset.extra(where=["1=1"])
    # ruleid: benems-no-raw-sql-escapes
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
REGION = os.environ.get("AWS_REGION", "eu-west-1")


def outbound(url):
    # ruleid: benems-no-tls-verification-off
    requests.get(url, verify=False)
    # ruleid: benems-no-tls-verification-off
    httpx.Client(verify=False)
    # ok: benems-no-tls-verification-off
    requests.get(url, timeout=5)


def writes(Model, request):
    # ruleid: benems-no-request-mass-assignment
    Model.objects.create(**request.POST)
    # ruleid: benems-no-request-mass-assignment
    Model.objects.filter(pk=1).update(**json.loads(request.body))
    # ok: benems-no-request-mass-assignment
    Model.objects.create(name=request.POST["name"])
