"""The questionnaires graduates already answer, as versions of survey instruments."""

import uuid
from typing import Any

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.utils import timezone

_VERSIONS = "surveys_surveyinstrumentversion"
_GUARD = "surveys_instver_worm_guard"
_NAMESPACE = uuid.UUID("5d0f3a52-6b52-4d3f-9f0a-0f6f1f8f7c10")


def _question(kind: str, question_id: str, label: str, **fields: object) -> dict[str, object]:
    return {
        "kind": kind,
        "id": question_id,
        "label": label,
        "help_text": "",
        "required": True,
        "eligibility_safe": False,
        "bank_version_id": "",
        **fields,
    }


def _scale(question_id: str, label: str) -> dict[str, object]:
    return _question(
        "likert_scale", question_id, label, min_value=1, max_value=5, min_label="", max_label="", allow_na=False
    )


def _text(question_id: str, label: str) -> dict[str, object]:
    return _question("long_text", question_id, label, max_length=1000)


_SETTLED = _scale("work", "How settled do you feel in your current work or study?")
_SUPPORT = _text("support", "What support would help you most right now?")
_GOAL = _text("goal", "What is one goal you are working towards this term?")

# Fixed copies, so this migration never changes meaning; a test compares them with the questionnaires in use.
INSTRUMENTS: list[tuple[str, str, list[list[dict[str, object]]]]] = [
    ("INS-CHECKIN", "Graduate check-in", [[_SETTLED, _SUPPORT], [_SETTLED, _GOAL, _SUPPORT]]),
    (
        "INS-MENTOR",
        "Mentoring feedback",
        [
            [
                _scale("useful", "How useful were your mentoring sessions this term?"),
                _text("change", "What would you change about mentoring?"),
            ]
        ],
    ),
]


def _as_the_system(schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Row-level security binds the tables' owner too."""
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("SELECT set_config('app.is_system', 'on', true)", params=None)


def _definition(title: str, questions: list[dict[str, object]]) -> dict[str, Any]:
    return {"title": title, "introduction": "", "questions": questions, "rules": []}


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _as_the_system(schema_editor)
    instruments = apps.get_model("surveys", "SurveyInstrument")
    versions = apps.get_model("surveys", "SurveyInstrumentVersion")
    now = timezone.now()
    for code, title, every_version in INSTRUMENTS:
        instrument = instruments.objects.create(
            id=uuid.uuid5(_NAMESPACE, code), code=code, title=title, created_at=now, updated_at=now
        )
        for number, questions in enumerate(every_version, start=1):
            versions.objects.create(
                id=uuid.uuid5(_NAMESPACE, f"{code}/{number}"),
                instrument=instrument,
                template_version=number,
                status="published",
                title=title,
                question_count=len(questions),
                definition=_definition(title, questions),
                created_at=now,
                published_at=now,
            )


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Fails while a campaign uses one of them. A published version cannot be deleted while its guard is on."""
    _as_the_system(schema_editor)
    on_server = schema_editor.connection.vendor == "postgresql"
    if on_server:
        schema_editor.execute(f"ALTER TABLE {_VERSIONS} DISABLE TRIGGER {_GUARD}", params=None)
    for code, _, _ in INSTRUMENTS:
        schema_editor.execute(
            "DELETE FROM surveys_surveyinstrumentversion WHERE instrument_id IN "
            "(SELECT id FROM surveys_surveyinstrument WHERE code = %s)",
            [code],
        )
        schema_editor.execute("DELETE FROM surveys_surveyinstrument WHERE code = %s", [code])
    if on_server:
        # The checks on what was deleted wait for the end of the transaction, and a table with some pending
        # cannot be altered.
        schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE", params=None)
        schema_editor.execute(f"ALTER TABLE {_VERSIONS} ENABLE TRIGGER {_GUARD}", params=None)


class Migration(migrations.Migration):
    dependencies = [("surveys", "0002_survey_rules")]

    operations = [migrations.RunPython(forward, reverse)]
