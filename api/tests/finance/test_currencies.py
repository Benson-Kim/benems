"""Every table that names a currency takes the same four, whichever app it belongs to."""

from __future__ import annotations

import pytest
from django.apps import apps
from django.db import connection

from apps.platform.domain.money import Currency

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database"),
]


def test_every_table_with_a_currency_takes_all_four() -> None:
    tables = {
        model._meta.db_table
        for model in apps.get_models()
        if any(field.name == "currency" and field.choices for field in model._meta.local_fields)
    }
    assert {"finance_fundpool", "donors_donorfundedprogrammelink", "scholarships_scholarshipaward"} <= tables
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conrelid::regclass::text, pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE contype = 'c' AND pg_get_constraintdef(oid) ~ 'currency\\)::text = ANY'"
        )
        checks = dict(cursor.fetchall())
    assert {table for table in tables if table not in checks} == set()
    for table in tables:
        assert {code for code in Currency if f"'{code}'" in checks[table]} == set(Currency), table
