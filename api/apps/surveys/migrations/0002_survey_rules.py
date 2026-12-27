"""Who may see and change survey records, and what about them can never change, enforced by the database.

Row-level security decides who. Triggers decide what, for the server's own work too: a published version stays as
it was, a campaign keeps the terms it opened with, and answers are never rewritten. Composite keys hold every
assignment and answer to the exact version and mode of its campaign.

An anonymous answer is open to nobody but the server, and says nothing about who sent it or when.
"""

from collections.abc import Sequence
from string import Template

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.beneficiaries.db.row_access import owner_of, staff_over
from apps.platform.db.append_only import append_only_sql, purgeable_append_only_sql
from apps.platform.db.row_policies import (
    IS_ACTOR,
    Policy,
    fixed_columns,
    owner_reads_sql,
    secure_table,
    through,
)
from apps.surveys.db.row_access import covers_or_shared, covers_row

BANK_ITEM = "surveys_questionbankitem"
BANK_VERSION = "surveys_questionbankitemversion"
INSTRUMENT = "surveys_surveyinstrument"
INSTRUMENT_VERSION = "surveys_surveyinstrumentversion"
CAMPAIGN = "surveys_surveycampaign"
ASSIGNMENT = "surveys_surveyassignment"
DRAFT = "surveys_surveydraft"
SUBMISSION = "surveys_surveysubmission"
FILE = "surveys_surveydocumentlink"
NOTE = "surveys_surveystaffnote"
ANONYMOUS = "surveys_surveyanonymousresponse"
SCOPE = "identity_scopenode"

# Fixed copies of the policy's role sets, so this migration never changes meaning; a test compares them.
VIEW = (
    "System Admin",
    "Leadership coordinator",
    "Records steward",
    "Scholarship coordinator",
    "Mentor or survey coordinator",
)
MANAGE = ("System Admin", "Leadership coordinator", "Scholarship coordinator", "Mentor or survey coordinator")
PORTAL = (
    "Graduate",
    "Selected graduate facilitator",
    "System Admin",
    "Leadership coordinator",
    "Scholarship coordinator",
)
# A fixed copy of the time anonymous answers are kept; a test compares it.
ANONYMOUS_DAYS = 730

_manages = covers_row(MANAGE)
_owns = owner_of("beneficiary_id", PORTAL)


_ASSIGNED_TO_ACTOR = Template("EXISTS (SELECT 1 FROM $table mine WHERE $match AND $owned)")


def _assigned_to_actor(match: str) -> str:
    return _ASSIGNED_TO_ACTOR.substitute(table=ASSIGNMENT, match=match, owned=owner_of("mine.beneficiary_id", PORTAL))


def _through_submission(clause: str) -> str:
    return through(SUBMISSION, "submission_id", clause)


POLICIES: dict[str, list[Policy]] = {
    BANK_ITEM: [
        Policy("read", "SELECT", covers_or_shared(VIEW)),
        Policy("add", "INSERT", check=f"created_by_id = {IS_ACTOR} AND {_manages}"),
        Policy("change", "UPDATE", _manages, _manages),
    ],
    BANK_VERSION: [
        Policy("read", "SELECT", through(BANK_ITEM, "item_id", covers_or_shared(VIEW, "parent"))),
        Policy(
            "add",
            "INSERT",
            check=f"created_by_id = {IS_ACTOR} AND {through(BANK_ITEM, 'item_id', covers_row(MANAGE, 'parent'))}",
        ),
    ],
    INSTRUMENT: [
        Policy("read", "SELECT", covers_or_shared(VIEW)),
        Policy("add", "INSERT", check=f"created_by_id = {IS_ACTOR} AND {_manages}"),
        Policy("change", "UPDATE", _manages, _manages),
    ],
    INSTRUMENT_VERSION: [
        Policy("read", "SELECT", through(INSTRUMENT, "instrument_id", covers_or_shared(VIEW, "parent"))),
        Policy(
            "add",
            "INSERT",
            check=f"created_by_id = {IS_ACTOR} "
            f"AND {through(INSTRUMENT, 'instrument_id', covers_row(MANAGE, 'parent'))}",
        ),
        Policy(
            "change",
            "UPDATE",
            through(INSTRUMENT, "instrument_id", covers_row(MANAGE, "parent")),
            through(INSTRUMENT, "instrument_id", covers_row(MANAGE, "parent")),
        ),
        Policy("remove", "DELETE", through(INSTRUMENT, "instrument_id", covers_row(MANAGE, "parent"))),
        Policy(
            "owner_read",
            "SELECT",
            _assigned_to_actor(
                f"mine.instrument_id = {INSTRUMENT_VERSION}.instrument_id "
                f"AND mine.template_version = {INSTRUMENT_VERSION}.template_version"
            ),
        ),
    ],
    CAMPAIGN: [
        Policy("read", "SELECT", covers_or_shared(VIEW)),
        Policy("add", "INSERT", check=f"created_by_id = {IS_ACTOR} AND {_manages}"),
        Policy("change", "UPDATE", _manages, _manages),
        Policy("remove", "DELETE", _manages),
        Policy("owner_read", "SELECT", _assigned_to_actor(f"mine.campaign_id = {CAMPAIGN}.id")),
    ],
    # Staff cannot tell who has answered an anonymous campaign.
    ASSIGNMENT: [
        Policy("staff_read", "SELECT", f"mode = 'identified' AND {staff_over('beneficiary_id', VIEW)}"),
        Policy("owner_read", "SELECT", _owns),
    ],
    DRAFT: [
        Policy("owner_read", "SELECT", _owns),
        Policy("owner_add", "INSERT", check=_owns),
        Policy("owner_change", "UPDATE", _owns, _owns),
        Policy("owner_remove", "DELETE", _owns),
    ],
    SUBMISSION: [
        Policy("staff_read", "SELECT", staff_over("beneficiary_id", VIEW)),
        Policy("owner_read", "SELECT", _owns),
    ],
    FILE: [
        Policy("staff_read", "SELECT", _through_submission(staff_over("parent.beneficiary_id", VIEW))),
        Policy("owner_read", "SELECT", _through_submission(owner_of("parent.beneficiary_id", PORTAL))),
    ],
    NOTE: [
        Policy("staff_read", "SELECT", _through_submission(staff_over("parent.beneficiary_id", VIEW))),
        Policy(
            "staff_add",
            "INSERT",
            check=f"author_id = {IS_ACTOR} AND {_through_submission(staff_over('parent.beneficiary_id', MANAGE))}",
        ),
    ],
    ANONYMOUS: [],
}
# The commands the server's own work may use, for tables whose rows not even it may rewrite.
SYSTEM_COMMANDS = {
    BANK_VERSION: ("SELECT", "INSERT"),
    FILE: ("SELECT", "INSERT", "DELETE"),
    ANONYMOUS: ("SELECT", "INSERT", "DELETE"),
}

# (table, constraint, columns, target table, target columns)
COMPOSITE_KEYS = [
    *(
        (table, "in_a_registered_scope", "scope_id, scope_type", SCOPE, "id, kind")
        for table in (BANK_ITEM, INSTRUMENT, CAMPAIGN)
    ),
    *(
        (
            table,
            "of_one_version",
            "instrument_id, template_version",
            INSTRUMENT_VERSION,
            "instrument_id, template_version",
        )
        for table in (CAMPAIGN, ASSIGNMENT, SUBMISSION)
    ),
    (
        ASSIGNMENT,
        "on_its_campaigns_terms",
        "campaign_id, instrument_id, template_version, mode",
        CAMPAIGN,
        "id, instrument_id, template_version, mode",
    ),
    (
        SUBMISSION,
        "on_its_campaigns_terms",
        "campaign_id, instrument_id, template_version, mode",
        CAMPAIGN,
        "id, instrument_id, template_version, mode",
    ),
    (
        SUBMISSION,
        "by_the_person_assigned",
        "assignment_id, campaign_id, beneficiary_id, mode",
        ASSIGNMENT,
        "id, campaign_id, beneficiary_id, mode",
    ),
    (ANONYMOUS, "dated_by_its_campaign", "campaign_id, mode, bucket_date", CAMPAIGN, "id, mode, closes_on"),
]

REFUSE_IF = """
    CREATE FUNCTION surveys_refuse_if(refused boolean, message text) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
    BEGIN
        IF refused THEN
            RAISE EXCEPTION '%', message USING ERRCODE = '42501';
        END IF;
    END;
    $$
"""

VERSION_GUARD = """
    IF TG_OP = 'INSERT' THEN
        PERFORM surveys_refuse_if(
            NEW.status <> 'draft' AND NOT app_is_system(), 'a version starts as a draft');
    ELSIF TG_OP = 'DELETE' THEN
        PERFORM surveys_refuse_if(OLD.status <> 'draft', 'a published version is never deleted');
    ELSIF OLD.status = 'draft' THEN
        PERFORM surveys_refuse_if(NEW.status = 'retired', 'a draft is published before it is retired');
    ELSE
        PERFORM surveys_refuse_if(
            to_jsonb(NEW) - ARRAY['status', 'retired_by_id', 'retired_at']
            IS DISTINCT FROM to_jsonb(OLD) - ARRAY['status', 'retired_by_id', 'retired_at'],
            'a published version never changes');
        PERFORM surveys_refuse_if(
            NOT (OLD.status = 'published' AND NEW.status = 'retired'), 'a published version can only be retired');
    END IF;
"""

CAMPAIGN_GUARD = """
    IF TG_OP = 'INSERT' THEN
        PERFORM surveys_refuse_if(NEW.status <> 'draft', 'a campaign starts as a draft');
    ELSIF TG_OP = 'DELETE' THEN
        PERFORM surveys_refuse_if(OLD.status <> 'draft', 'a campaign that opened is never deleted');
    ELSE
        PERFORM surveys_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM surveys_refuse_if(
            (OLD.status, NEW.status) NOT IN (('draft', 'draft'), ('draft', 'open'), ('open', 'closed')),
            'a campaign opens once and closes once');
        PERFORM surveys_refuse_if(
            OLD.status <> 'draft'
            AND to_jsonb(NEW) - ARRAY['status', 'closed_at', 'submitted_count', 'version', 'updated_at']
            IS DISTINCT FROM to_jsonb(OLD) - ARRAY['status', 'closed_at', 'submitted_count', 'version', 'updated_at'],
            'a campaign keeps the terms it opened with');
        PERFORM surveys_refuse_if(
            NEW.status = 'open' AND NOT EXISTS (
                SELECT 1 FROM surveys_surveyinstrumentversion v
                WHERE v.instrument_id = NEW.instrument_id AND v.template_version = NEW.template_version
                  AND v.status = 'published'
            ),
            'a campaign sends out a published version');
    END IF;
    PERFORM surveys_refuse_if(
        TG_OP <> 'DELETE' AND NEW.mode = 'anonymous' AND EXISTS (
            SELECT 1 FROM surveys_surveyinstrumentversion v
            WHERE v.instrument_id = NEW.instrument_id AND v.template_version = NEW.template_version
              AND jsonb_path_exists(
                  v.definition,
                  '$.questions[*] ? (@.kind == "short_text" || @.kind == "long_text"'
                  ' || @.kind == "evidence_reference")')
        ),
        'an anonymous campaign asks for nothing written and no files');
"""

# A merge of two records of one person may move an assignment nobody has answered.
ASSIGNMENT_GUARD = """
    PERFORM surveys_refuse_if(OLD.status <> 'assigned', 'an answered survey stays as it is');
    PERFORM surveys_refuse_if(
        NEW.beneficiary_id IS DISTINCT FROM OLD.beneficiary_id
        AND (NOT app_is_system() OR NEW.status <> 'assigned'),
        'a survey stays with the person it was assigned to');
"""

# Erasing a person empties their answers. Nothing else about a submission ever changes.
SUBMISSION_GUARD = """
    PERFORM surveys_refuse_if(TG_OP = 'DELETE', 'answers are never deleted');
    PERFORM surveys_refuse_if(
        NOT app_is_system() OR NEW.structured_answers_json <> '{}'::jsonb
        OR to_jsonb(NEW) - 'structured_answers_json' IS DISTINCT FROM to_jsonb(OLD) - 'structured_answers_json',
        'answers never change once sent');
"""

# Closing a campaign locks its row, so an answer is either counted by the closing or refused here.
ANSWER_GUARD = """
    PERFORM surveys_refuse_if(
        NOT EXISTS (SELECT 1 FROM surveys_surveycampaign c WHERE c.id = NEW.campaign_id AND c.status = 'open'),
        'answers are taken while the campaign is open');
"""

# (table, function and trigger, events, body)
GUARDS = [
    (INSTRUMENT_VERSION, "surveys_version_guard", "INSERT OR UPDATE OR DELETE", VERSION_GUARD),
    (CAMPAIGN, "surveys_campaign_guard", "INSERT OR UPDATE OR DELETE", CAMPAIGN_GUARD),
    (ASSIGNMENT, "surveys_assignment_guard", "UPDATE", ASSIGNMENT_GUARD),
    (SUBMISSION, "surveys_submission_guard", "UPDATE OR DELETE", SUBMISSION_GUARD),
    (SUBMISSION, "surveys_submission_in_time", "INSERT", ANSWER_GUARD),
    (ANONYMOUS, "surveys_anonymous_in_time", "INSERT", ANSWER_GUARD),
]
FIXED = {
    BANK_ITEM: ("id", "scope_type", "scope_id", "kind", "created_by_id", "created_at"),
    INSTRUMENT: ("id", "code", "scope_type", "scope_id", "created_by_id", "created_at"),
    INSTRUMENT_VERSION: ("id", "instrument_id", "template_version", "created_by_id", "created_at"),
    CAMPAIGN: ("id", "created_by_id", "created_at"),
    ASSIGNMENT: ("id", "campaign_id", "instrument_id", "template_version", "mode", "created_at"),
    DRAFT: ("id", "assignment_id", "beneficiary_id"),
    FILE: ("id", "submission_id", "question_id", "document_id"),
    NOTE: ("id", "submission_id", "author_id", "created_at"),
}

Statements = tuple[list[str], list[str]]


def _function(name: str, body: str) -> str:
    return f"""
    CREATE FUNCTION {name}() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    BEGIN
        {body}
        RETURN COALESCE(NEW, OLD);
    END;
    $$
    """


def _own_rules() -> Statements:
    keys = [(table, f"{table}_{name}", *rest) for table, name, *rest in COMPOSITE_KEYS]
    forward = [
        REFUSE_IF,
        *(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) "
            f"REFERENCES {target} ({target_columns}) DEFERRABLE INITIALLY DEFERRED"
            for table, name, columns, target, target_columns in keys
        ),
        *(_function(name, body) for _, name, _, body in GUARDS),
        *(
            f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
            for table, name, events, _ in GUARDS
        ),
        *(f"REVOKE ALL ON FUNCTION {name}() FROM PUBLIC" for _, name, *_ in GUARDS),
    ]
    reverse = [
        *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, *_ in GUARDS),
        *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, *_ in GUARDS),
        *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for table, name, *_ in reversed(keys)),
        "DROP FUNCTION IF EXISTS surveys_refuse_if(boolean, text)",
    ]
    return forward, reverse


STEPS: list[Statements] = [
    _own_rules(),
    *(fixed_columns(table, columns, even_for_the_system=True) for table, columns in FIXED.items()),
    append_only_sql(BANK_VERSION),
    purgeable_append_only_sql(ANONYMOUS, since="bucket_date", days=ANONYMOUS_DAYS),
    *(
        secure_table(table, policies, system=SYSTEM_COMMANDS.get(table, ("ALL",)))
        for table, policies in POLICIES.items()
    ),
    # What the guards look up runs with the owner's rights, which forced row-level security binds as well.
    owner_reads_sql(INSTRUMENT_VERSION, name="guard_read"),
    owner_reads_sql(CAMPAIGN, name="guard_read"),
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: Sequence[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for statements, _ in STEPS:
        _run(schema_editor, statements)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for _, statements in reversed(STEPS):
        _run(schema_editor, statements)


class Migration(migrations.Migration):
    dependencies = [
        ("surveys", "0001_initial"),
        ("beneficiaries", "0003_row_access_and_guards"),
        ("identity", "0013_active_grant_checks"),
        ("platform", "0005_generic_append_only_guard"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
