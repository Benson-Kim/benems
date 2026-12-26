"""The server refuses a database account that row-level security does not bind."""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from django.core.management import call_command
from django.core.management.commands import migrate
from django.db import connection, transaction
from django.db.backends.base.base import BaseDatabaseWrapper
from django.test import Client

from apps.filestore import worker
from apps.platform.http.health import readiness
from apps.platform.services import database_role
from apps.platform.services.database_role import UnsafeDatabaseRoleError, changing_tables, check_new_connection

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_authz,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database"),
]
PLAIN = "NOSUPERUSER NOBYPASSRLS"


@pytest.fixture
def another(settings: Any) -> Iterator[BaseDatabaseWrapper]:
    """A second connection, opened before the rule applies. Closing it undoes everything done on it."""
    settings.REQUIRE_BOUND_DATABASE_ROLE = False
    opened = connection.copy()
    opened.connect()
    with opened.cursor() as cursor:
        cursor.execute("BEGIN")
    settings.REQUIRE_BOUND_DATABASE_ROLE = True
    yield opened
    opened.close()


def _signed_in_as_the_last_role(opened: BaseDatabaseWrapper, *statements: str) -> None:
    with opened.cursor() as cursor:
        cursor.execute("CREATE TABLE public.role_sample (place int)")
        for statement in statements:
            cursor.execute(statement)
        cursor.execute("SET LOCAL SESSION AUTHORIZATION sample_server")


def test_an_account_that_owns_nothing_may_serve(another: BaseDatabaseWrapper) -> None:
    _signed_in_as_the_last_role(
        another,
        f"CREATE ROLE sample_server {PLAIN}",
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.role_sample TO sample_server",
    )
    check_new_connection(None, another)
    assert another.connection is not None


@pytest.mark.parametrize(
    ("statements", "reason"),
    [
        (
            [f"CREATE ROLE sample_server {PLAIN}", "ALTER TABLE public.role_sample OWNER TO sample_server"],
            "owns_tables",
        ),
        (
            [
                f"CREATE ROLE sample_owner {PLAIN}",
                "ALTER TABLE public.role_sample OWNER TO sample_owner",
                f"CREATE ROLE sample_server {PLAIN} NOINHERIT IN ROLE sample_owner",
            ],
            "owns_tables",
        ),
        (["CREATE ROLE sample_server NOSUPERUSER BYPASSRLS"], "bypasses_row_security"),
        (
            [
                "CREATE ROLE sample_reader NOSUPERUSER BYPASSRLS",
                f"CREATE ROLE sample_server {PLAIN} IN ROLE sample_reader",
            ],
            "bypasses_row_security",
        ),
        (["CREATE ROLE sample_server SUPERUSER"], "superuser"),
    ],
    ids=["owner", "member of the owner", "bypasses", "member of one that bypasses", "superuser"],
)
def test_an_account_the_rules_do_not_bind_is_refused(
    another: BaseDatabaseWrapper, statements: list[str], reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    _signed_in_as_the_last_role(another, *statements)
    with caplog.at_level(logging.ERROR), pytest.raises(UnsafeDatabaseRoleError, match="sample_server"):
        check_new_connection(None, another)
    [record] = [record for record in caplog.records if getattr(record, "event", "") == "unsafe_database_role"]
    assert reason in record.__dict__["reasons"]
    # A connection left open would be used again without a check.
    assert another.connection is None


def test_a_check_that_fails_closes_the_connection_too(
    another: BaseDatabaseWrapper, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(database_role, "_POWERS", "SELECT 1 / 0")
    with pytest.raises(Exception, match="division by zero"):
        check_new_connection(None, another)
    assert another.connection is None


@pytest.fixture
def signed_in_as_administrator(settings: Any) -> None:
    """The tests sign in with an account that may do anything, which is what the rule refuses."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper FROM pg_roles WHERE rolname = session_user")
        if cursor.fetchone() != (True,):
            pytest.skip("Needs a connection as a superuser.")
    settings.REQUIRE_BOUND_DATABASE_ROLE = True


@pytest.mark.usefixtures("signed_in_as_administrator")
def test_every_new_connection_is_checked_except_for_migrations(monkeypatch: pytest.MonkeyPatch) -> None:
    def connect() -> None:
        opened = connection.copy()
        opened.connect()
        opened.close()

    for _ in range(2):
        with pytest.raises(UnsafeDatabaseRoleError):
            connect()
    with changing_tables():
        connect()
    monkeypatch.setattr(migrate.Command, "handle", lambda *args, **options: connect())
    call_command("migrate")
    with pytest.raises(UnsafeDatabaseRoleError):
        connect()


@pytest.mark.usefixtures("signed_in_as_administrator")
def test_a_web_process_does_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    import config.wsgi

    monkeypatch.setattr(database_role, "connection", connection.copy())
    with pytest.raises(UnsafeDatabaseRoleError):
        importlib.reload(config.wsgi)


@pytest.mark.usefixtures("signed_in_as_administrator")
def test_a_web_process_starts_while_the_database_is_away(monkeypatch: pytest.MonkeyPatch) -> None:
    unreachable = connection.copy()
    unreachable.settings_dict = {**unreachable.settings_dict, "HOST": "127.0.0.1", "PORT": "1"}
    monkeypatch.setattr(database_role, "connection", unreachable)
    database_role.check_before_serving()


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("signed_in_as_administrator")
def test_nothing_is_served_or_processed() -> None:
    def refused(work: Callable[[], object]) -> None:
        connection.close()
        with pytest.raises(UnsafeDatabaseRoleError):
            work()

    refused(worker.drain)
    refused(lambda: transaction.atomic().__enter__())
    connection.close()
    readiness.forget()
    assert Client().get("/health/ready").status_code == 503
