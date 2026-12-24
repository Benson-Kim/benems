"""Every text, date and structured column about a beneficiary is either personal data or listed here as not."""

from __future__ import annotations

from django.apps import apps
from django.db import models

from apps.beneficiaries.services.personal_data import personal_columns

NOT_PERSONAL = {
    "beneficiaries_beneficiary": {"stage", "status"},
    "beneficiaries_beneficiarystatushistory": {"from_status", "to_status", "effective_on"},
    "beneficiaries_familynote": {"category", "audience", "noted_on"},
    "beneficiaries_beneficiaryobservation": {"tone", "category", "subject", "audience", "observed_on"},
    "beneficiaries_beneficiarymergerequest": {"status", "moved"},
    "education_academicrecord": {"academic_year", "term", "recorded_on"},
    "education_surveysubmission": {"instrument_id", "status", "assigned_on", "due_on"},
    "education_transcriptsubmission": {"period", "file_type", "uploaded_on", "status"},
}


def test_every_column_is_classified_once() -> None:
    registered: dict[str, set[str]] = {}
    for column in personal_columns():
        registered.setdefault(column.model._meta.db_table, set()).add(column.column)
    for label in ("beneficiaries", "education", "messaging"):
        for model in apps.get_app_config(label).get_models():
            table = model._meta.db_table
            found = {
                field.name
                for field in model._meta.concrete_fields
                if isinstance(field, (models.CharField, models.TextField, models.JSONField, models.DateField))
                and not isinstance(field, models.DateTimeField)
            }
            personal, other = registered.get(table, set()), NOT_PERSONAL.get(table, set())
            assert not personal & other, table
            assert found <= personal | other, f"Classify {sorted(found - personal - other)} of {table}"


def test_only_the_marks_of_a_term_outlive_an_erasure() -> None:
    fixed = {(column.model._meta.db_table, column.column) for column in personal_columns() if not column.erasable}
    marks = ("level", "average_grade", "grade_label", "grade_points", "position")
    assert fixed == {("education_academicrecord", column) for column in marks}
