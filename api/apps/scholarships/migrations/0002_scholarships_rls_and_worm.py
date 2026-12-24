"""Who may see or change scholarship records, and which changes a record allows, enforced by the database.

Row-level security decides who. People may read what the policies below show them and may insert only an
application, a review or a decision of their own; every other write comes from the server's own code, which
works in system context while still naming the person. The guard triggers therefore apply in system context
too: they check that each row names the person acting and that the record allows the step.

Guards and helpers read with system rights, so a row the person may not see still counts against them. They
switch app.is_system themselves, because these tables force row-level security on their owner as well, and
they put pg_temp last in the search path, so a temporary table can never stand in for a real one.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import append_only_sql
from apps.platform.db.row_policies import role_array

CYCLE = "scholarships_scholarshipcycle"
APPLICATION = "scholarships_scholarshipapplication"
REVISION = "scholarships_scholarshiprevision"
CHECKLIST = "scholarships_applicationchecklistitem"
CONFLICT = "scholarships_scholarshipconflict"
ASSIGNMENT = "scholarships_reviewassignment"
REVIEW = "scholarships_scholarshipreview"
DECISION = "scholarships_scholarshipdecision"
AWARD = "scholarships_scholarshipaward"
TRANSITION = "scholarships_awardtransition"
SCOPE = "identity_scopenode"
APPEND_ONLY = (REVISION, CONFLICT, REVIEW, DECISION, TRANSITION)
CHANGEABLE = (CYCLE, APPLICATION, CHECKLIST, ASSIGNMENT, AWARD)
TABLES = (*CHANGEABLE, *APPEND_ONLY)


# Fixed copies of the policy's role sets, so this migration never changes meaning; a test compares them.
STAFF_READERS = (
    "System Admin",
    "Leadership coordinator",
    "Records steward",
    "Scholarship coordinator",
    "Scholarship approver",
)
# A records steward keeps the files in order and has no part in judging, so reviewers' notes stay closed to them.
REVIEW_READERS = tuple(name for name in STAFF_READERS if name != "Records steward")
MANAGERS = ("System Admin", "Leadership coordinator", "Scholarship coordinator")
RECOMMENDERS = ("System Admin", "Scholarship reviewer", "Scholarship coordinator", "Scholarship approver")
DECIDERS = ("System Admin", "Scholarship approver")

SYSTEM = "(SELECT app_is_system())"
ACTOR = "(SELECT app_actor_id())"
STAFF = f"(SELECT app_has_org_grant({role_array(STAFF_READERS)}))"
JUDGES = f"(SELECT app_has_org_grant({role_array(REVIEW_READERS)}))"
REVIEWER = f"(SELECT app_has_org_grant({role_array(('Scholarship reviewer',))}))"
OWN_GRADUATES = f"(SELECT app_granted_scope_ids('GRADUATE', {role_array(('Graduate',))}))::uuid[]"


def _case(column: str) -> str:
    """Looked up once for the statement, not once for each row."""
    return f"{column} <> ALL ((SELECT app_recused_scholarship_ids())::uuid[])"


def _impartial(column: str) -> str:
    return f"NOT (SELECT app_has_scholarship_conflict({column}))"


def _assigned(column: str) -> str:
    return f"(SELECT app_is_assigned_scholarship_reviewer({column}))"


def _owned(column: str) -> str:
    return f"(SELECT app_owns_scholarship_application({column}))"


# (table, policy, command, condition)
POLICIES = [
    *((table, "system_read", "SELECT", SYSTEM) for table in TABLES),
    *((table, "system_insert", "INSERT", SYSTEM) for table in TABLES),
    *((table, "system_update", "UPDATE", SYSTEM) for table in CHANGEABLE),
    (CYCLE, "staff_read", "SELECT", f"{STAFF} OR {REVIEWER}"),
    (CYCLE, "graduate_read", "SELECT", f"state <> 'DRAFT' AND (SELECT app_has_role({role_array(('Graduate',))}))"),
    (APPLICATION, "staff_read", "SELECT", f"{STAFF} AND {_case('id')}"),
    (APPLICATION, "reviewer_read", "SELECT", f"{REVIEWER} AND {_assigned('id')} AND {_case('id')}"),
    (APPLICATION, "graduate_read", "SELECT", f"archived_at IS NULL AND beneficiary_id = ANY ({OWN_GRADUATES})"),
    (
        APPLICATION,
        "staff_insert",
        "INSERT",
        f"source = 'STAFF_ENTRY' AND created_by_id = {ACTOR} "
        f"AND (SELECT app_has_org_grant({role_array(MANAGERS)})) "
        "AND NOT (SELECT app_is_linked_to_graduate(beneficiary_id))",
    ),
    (
        APPLICATION,
        "graduate_insert",
        "INSERT",
        f"source = 'PORTAL' AND created_by_id = {ACTOR} AND beneficiary_id = ANY ({OWN_GRADUATES})",
    ),
    *(
        policy
        # Reviewers judge without seeing earlier outcomes, and the reason for reopening a case tells one.
        for table, unseen in ((REVISION, " AND kind <> 'RECONSIDERATION'"), (CHECKLIST, ""))
        for policy in (
            (table, "staff_read", "SELECT", f"{STAFF} AND {_case('application_id')}"),
            (
                table,
                "reviewer_read",
                "SELECT",
                f"{REVIEWER} AND {_assigned('application_id')} AND {_case('application_id')}{unseen}",
            ),
        )
    ),
    # Staff notes on a revision stay with staff; a request for information is addressed to the graduate.
    (
        REVISION,
        "graduate_read",
        "SELECT",
        f"(kind = 'INFORMATION_REQUESTED' OR created_by_id = {ACTOR}) AND {_owned('application_id')}",
    ),
    (CHECKLIST, "graduate_read", "SELECT", _owned("application_id")),
    (CONFLICT, "staff_read", "SELECT", f"{STAFF} AND {_case('application_id')}"),
    (ASSIGNMENT, "staff_read", "SELECT", f"{STAFF} AND {_case('application_id')}"),
    (ASSIGNMENT, "reviewer_read", "SELECT", f"{REVIEWER} AND reviewer_id = {ACTOR} AND {_case('application_id')}"),
    # Staff who still owe this case their own recommendation do not read their colleagues' first.
    (
        REVIEW,
        "staff_read",
        "SELECT",
        f"{JUDGES} AND {_case('application_id')} "
        f"AND (reviewer_id = {ACTOR} OR NOT (SELECT app_owes_scholarship_review(application_id)))",
    ),
    (REVIEW, "reviewer_read", "SELECT", f"{REVIEWER} AND reviewer_id = {ACTOR} AND {_case('application_id')}"),
    (
        REVIEW,
        "reviewer_insert",
        "INSERT",
        f"reviewer_id = {ACTOR} AND (SELECT app_has_org_grant({role_array(RECOMMENDERS)})) "
        f"AND {_assigned('application_id')} AND {_impartial('application_id')}",
    ),
    (DECISION, "staff_read", "SELECT", f"{STAFF} AND {_case('application_id')}"),
    (
        DECISION,
        "decider_insert",
        "INSERT",
        f"source = 'PORTAL' AND decided_by_id = {ACTOR} "
        f"AND (SELECT app_has_org_grant({role_array(DECIDERS)})) AND {_impartial('application_id')}",
    ),
    (AWARD, "staff_read", "SELECT", f"{STAFF} AND {_case('application_id')}"),
    (AWARD, "graduate_read", "SELECT", _owned("application_id")),
    # Follows the award's own policies.
    (
        TRANSITION,
        "award_read",
        "SELECT",
        "EXISTS (SELECT 1 FROM scholarships_scholarshipaward a WHERE a.id = award_id)",
    ),
]

# (table, constraint, columns, target table, target columns)
COMPOSITE_KEYS = [
    (
        APPLICATION,
        "predecessor_same_graduate",
        "beneficiary_id, predecessor_application_id",
        APPLICATION,
        "beneficiary_id, id",
    ),
    (APPLICATION, "decision_is_own", "id, effective_decision_id", DECISION, "application_id, id"),
    (APPLICATION, "revision_exists", "id, current_revision", REVISION, "application_id, revision_number"),
    (APPLICATION, "material_exists", "id, current_material_revision", REVISION, "application_id, revision_number"),
    (
        REVIEW,
        "assignment_matches",
        "assignment_id, application_id, reviewer_id",
        ASSIGNMENT,
        "id, application_id, reviewer_id",
    ),
    (REVIEW, "revision_exists", "application_id, revision_number", REVISION, "application_id, revision_number"),
    (REVIEW, "supersedes_own", "assignment_id, supersedes_id", REVIEW, "assignment_id, id"),
    (DECISION, "revision_exists", "application_id, revision_number", REVISION, "application_id, revision_number"),
    (DECISION, "supersedes_own", "application_id, supersedes_id", DECISION, "application_id, id"),
    (DECISION, "review_is_own", "application_id, supporting_review_id", REVIEW, "application_id, id"),
    (AWARD, "decision_is_own", "effective_decision_id, application_id", DECISION, "id, application_id"),
]

HELPERS = [
    # Every beneficiary record that is or was this person: those they were ever given a graduate's access to, those
    # linked to their account now, and any duplicates merged together with either.
    """
    CREATE OR REPLACE FUNCTION app_beneficiaries_who_are(person uuid) RETURNS uuid[]
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        kept uuid[];
        records uuid[];
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        SELECT ARRAY(
            SELECT COALESCE(b.merged_into_id, b.id) FROM beneficiaries_beneficiary b
            WHERE b.user_id = person OR b.id IN (
                SELECT g.scope_id FROM identity_rolegrant g
                WHERE g.user_id = person AND g.role = 'Graduate' AND g.scope_type = 'GRADUATE'
            )
        ) INTO kept;
        SELECT ARRAY(
            SELECT b.id FROM beneficiaries_beneficiary b WHERE b.id = ANY (kept) OR b.merged_into_id = ANY (kept)
        ) INTO records;
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN records;
    END;
    $$
    """,
    # True for someone who declared a conflict with the case, and for its own graduate. An unknown case counts as a
    # conflict.
    """
    CREATE OR REPLACE FUNCTION app_scholarship_recusal(target_app_id uuid, person uuid) RETURNS boolean
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        recused boolean;
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        SELECT EXISTS (
                SELECT 1 FROM scholarships_scholarshipconflict c
                WHERE c.application_id = target_app_id AND c.user_id = person
            ) OR a.beneficiary_id = ANY (app_beneficiaries_who_are(person))
        INTO recused
        FROM scholarships_scholarshipapplication a WHERE a.id = target_app_id;
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN COALESCE(recused, true);
    END;
    $$
    """,
    # Someone who neither recommends nor decides is told of a conflict with every case, whether or not it exists.
    f"""
    CREATE OR REPLACE FUNCTION app_has_scholarship_conflict(target_app_id uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT CASE
            WHEN app_has_org_grant({role_array(sorted({*RECOMMENDERS, *DECIDERS}))})
            THEN app_scholarship_recusal(target_app_id, app_actor_id())
            ELSE true
        END
    $$
    """,
    f"""
    CREATE OR REPLACE FUNCTION app_works_on_scholarships() RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT app_has_org_grant({role_array((*STAFF_READERS, "Scholarship reviewer"))})
    $$
    """,
    # The same question for a whole list: every case the caller must not see. Anyone who works on no cases gets
    # null, not an empty list: a comparison with null lets no row through, and says nothing about which exist.
    """
    CREATE OR REPLACE FUNCTION app_recused_scholarship_ids() RETURNS uuid[]
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        recused uuid[];
    BEGIN
        IF NOT app_works_on_scholarships() THEN
            RETURN NULL;
        END IF;
        PERFORM set_config('app.is_system', 'on', true);
        SELECT ARRAY(
            SELECT c.application_id FROM scholarships_scholarshipconflict c WHERE c.user_id = app_actor_id()
            UNION
            SELECT a.id FROM scholarships_scholarshipapplication a
            WHERE a.beneficiary_id = ANY (app_beneficiaries_who_are(app_actor_id()))
        ) INTO recused;
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN recused;
    END;
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_is_linked_to_graduate(target_graduate_id uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT target_graduate_id = ANY (app_beneficiaries_who_are(app_actor_id()))
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_is_assigned_scholarship_reviewer(target_app_id uuid) RETURNS boolean
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        assigned boolean;
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        SELECT EXISTS (
            SELECT 1 FROM scholarships_reviewassignment r
            WHERE r.application_id = target_app_id AND r.reviewer_id = app_actor_id() AND r.state = 'ASSIGNED'
        ) INTO assigned;
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN assigned;
    END;
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_owes_scholarship_review(target_app_id uuid) RETURNS boolean
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        owes boolean;
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        SELECT EXISTS (
            SELECT 1 FROM scholarships_reviewassignment r
            JOIN scholarships_scholarshipapplication a ON a.id = r.application_id
            WHERE r.application_id = target_app_id AND r.reviewer_id = app_actor_id() AND r.state = 'ASSIGNED'
              AND NOT EXISTS (
                SELECT 1 FROM scholarships_scholarshipreview v
                WHERE v.assignment_id = r.id AND v.revision_number >= a.current_material_revision
              )
        ) INTO owes;
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN owes;
    END;
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_owns_scholarship_application(target_app_id uuid) RETURNS boolean
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        own_graduates uuid[] := app_granted_scope_ids('GRADUATE', ARRAY['Graduate']);
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        owned boolean;
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        SELECT EXISTS (
            SELECT 1 FROM scholarships_scholarshipapplication a
            WHERE a.id = target_app_id AND a.archived_at IS NULL AND a.beneficiary_id = ANY (own_graduates)
        ) INTO owned;
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN owned;
    END;
    $$
    """,
    # Call only from a guard, which has already switched to system rights.
    """
    CREATE OR REPLACE FUNCTION app_scholarship_review_counts(target_review_id uuid, material_revision integer)
    RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 FROM scholarships_scholarshipreview v
            JOIN scholarships_reviewassignment r ON r.id = v.assignment_id
            WHERE v.id = target_review_id AND v.revision_number >= material_revision AND r.state = 'ASSIGNED'
              AND NOT EXISTS (SELECT 1 FROM scholarships_scholarshipreview later WHERE later.supersedes_id = v.id)
              AND NOT app_scholarship_recusal(v.application_id, v.reviewer_id)
        )
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_scholarship_case_is_ready(
        target_app_id uuid, target_cycle_id uuid, material_revision integer
    ) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT (
            SELECT count(*) FROM scholarships_scholarshipreview v
            WHERE v.application_id = target_app_id AND app_scholarship_review_counts(v.id, material_revision)
        ) >= (SELECT c.min_required_reviews FROM scholarships_scholarshipcycle c WHERE c.id = target_cycle_id)
        AND NOT EXISTS (
            SELECT 1 FROM scholarships_applicationchecklistitem i
            WHERE i.application_id = target_app_id AND i.is_required AND i.status NOT IN ('VERIFIED', 'WAIVED')
        )
    $$
    """,
]
# Answers about anyone, so only the functions above may ask.
PRIVATE_HELPERS = [
    "app_beneficiaries_who_are(uuid)",
    "app_scholarship_recusal(uuid, uuid)",
    "app_scholarship_review_counts(uuid, integer)",
    "app_scholarship_case_is_ready(uuid, uuid, integer)",
]
HELPER_SIGNATURES = [
    "app_scholarship_case_is_ready(uuid, uuid, integer)",
    "app_scholarship_review_counts(uuid, integer)",
    "app_owns_scholarship_application(uuid)",
    "app_owes_scholarship_review(uuid)",
    "app_is_assigned_scholarship_reviewer(uuid)",
    "app_is_linked_to_graduate(uuid)",
    "app_has_scholarship_conflict(uuid)",
    "app_recused_scholarship_ids()",
    "app_works_on_scholarships()",
    "app_scholarship_recusal(uuid, uuid)",
    "app_beneficiaries_who_are(uuid)",
]

GUARD_HELPERS = [
    """
    CREATE OR REPLACE FUNCTION scholarships_refuse_if(refused boolean, message text) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
    BEGIN
        IF refused THEN
            RAISE EXCEPTION '%', message USING ERRCODE = '42501';
        END IF;
    END;
    $$
    """,
]

GUARD_CYCLE = """
    PERFORM scholarships_refuse_if(
        jsonb_typeof(NEW.required_checklist_keys) <> 'array' OR jsonb_array_length(NEW.required_checklist_keys) > 20,
        'a cycle lists at most 20 checklist items');
    IF TG_OP = 'INSERT' THEN
        PERFORM scholarships_refuse_if(
            NEW.created_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM scholarships_refuse_if(NEW.state <> 'DRAFT' OR NEW.version <> 1, 'a cycle starts as a draft');
    ELSE
        PERFORM scholarships_refuse_if(
            (NEW.id, NEW.programme_code, NEW.created_by_id, NEW.created_at)
            IS DISTINCT FROM (OLD.id, OLD.programme_code, OLD.created_by_id, OLD.created_at),
            'this part of the record never changes');
        PERFORM scholarships_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM scholarships_refuse_if(
            OLD.state <> 'DRAFT' AND (NEW.min_required_reviews, NEW.required_checklist_keys)
            IS DISTINCT FROM (OLD.min_required_reviews, OLD.required_checklist_keys),
            'review rules settle when a cycle opens');
        PERFORM scholarships_refuse_if(
            NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN
            (('DRAFT', 'OPEN'), ('OPEN', 'CLOSED'), ('CLOSED', 'OPEN')),
            'a cycle cannot take that step');
    END IF;
"""

GUARD_APPLICATION = """
    IF NEW.predecessor_application_id IS NOT NULL
       AND (TG_OP = 'INSERT' OR NEW.predecessor_application_id IS DISTINCT FROM OLD.predecessor_application_id) THEN
        SELECT p.state, p.created_at INTO predecessor
        FROM scholarships_scholarshipapplication p WHERE p.id = NEW.predecessor_application_id;
        PERFORM scholarships_refuse_if(
            predecessor.state IS NULL OR predecessor.state NOT IN ('APPROVED', 'DECLINED', 'WITHDRAWN')
            OR predecessor.created_at >= NEW.created_at,
            'a predecessor is an earlier, finished application');
    END IF;

    IF TG_OP = 'INSERT' THEN
        PERFORM scholarships_refuse_if(
            NEW.created_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM scholarships_refuse_if(
            NEW.version <> 1 OR NEW.portal_version <> 1 OR NEW.current_revision <> 1 OR NEW.archived_at IS NOT NULL
            OR NEW.effective_decision_id IS NOT NULL OR NEW.state = 'DECISION_READY'
            OR (NEW.source <> 'HISTORICAL_IMPORT' AND NEW.state <> 'DRAFT'),
            'an application starts as a draft');
    ELSE
        PERFORM scholarships_refuse_if(
            (NEW.id, NEW.reference_code, NEW.cycle_id, NEW.beneficiary_id, NEW.source, NEW.provenance_ref,
             NEW.created_by_id, NEW.created_at)
            IS DISTINCT FROM
            (OLD.id, OLD.reference_code, OLD.cycle_id, OLD.beneficiary_id, OLD.source, OLD.provenance_ref,
             OLD.created_by_id, OLD.created_at),
            'this part of the record never changes');
        PERFORM scholarships_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM scholarships_refuse_if(
            NEW.portal_version NOT IN (OLD.portal_version, OLD.portal_version + 1),
            'the version a graduate sees counts up one at a time');
        PERFORM scholarships_refuse_if(
            OLD.received_on IS NOT NULL AND NEW.received_on IS DISTINCT FROM OLD.received_on,
            'the day an application was received never changes');
        PERFORM scholarships_refuse_if(
            NEW.current_revision NOT IN (OLD.current_revision, OLD.current_revision + 1)
            OR (NEW.current_material_revision <> OLD.current_material_revision
                AND (NEW.current_revision = OLD.current_revision
                     OR NEW.current_material_revision <> NEW.current_revision)),
            'revisions count up one at a time');
        PERFORM scholarships_refuse_if(
            (NEW.course_label, NEW.enrollment_id, NEW.predecessor_application_id)
            IS DISTINCT FROM (OLD.course_label, OLD.enrollment_id, OLD.predecessor_application_id)
            AND NEW.current_material_revision = OLD.current_material_revision,
            'a changed case needs a material revision');
        PERFORM scholarships_refuse_if(
            OLD.state IN ('APPROVED', 'DECLINED', 'WITHDRAWN') AND NEW.state = OLD.state
            AND (NEW.current_revision, NEW.effective_decision_id, NEW.withdrawal_reason)
            IS DISTINCT FROM (OLD.current_revision, OLD.effective_decision_id, OLD.withdrawal_reason),
            'a finished application does not change');
        PERFORM scholarships_refuse_if(
            NEW.state <> OLD.state AND NOT CASE OLD.state
                WHEN 'DRAFT' THEN NEW.state IN ('SUBMITTED', 'WITHDRAWN')
                WHEN 'SUBMITTED' THEN NEW.state IN
                    ('UNDER_REVIEW', 'DECISION_READY', 'NEEDS_INFORMATION', 'WITHDRAWN')
                WHEN 'UNDER_REVIEW' THEN NEW.state IN
                    ('SUBMITTED', 'DECISION_READY', 'NEEDS_INFORMATION', 'WITHDRAWN')
                WHEN 'NEEDS_INFORMATION' THEN NEW.state IN
                    ('SUBMITTED', 'UNDER_REVIEW', 'DECISION_READY', 'WITHDRAWN')
                WHEN 'DECISION_READY' THEN NEW.state IN
                    ('SUBMITTED', 'UNDER_REVIEW', 'NEEDS_INFORMATION', 'APPROVED', 'DECLINED', 'WITHDRAWN')
                WHEN 'WITHDRAWN' THEN false
                ELSE NEW.state IN ('SUBMITTED', 'UNDER_REVIEW')
            END
            AND NOT (NEW.source = 'HISTORICAL_IMPORT' AND NEW.state IN ('APPROVED', 'DECLINED')
                     AND OLD.state <> 'WITHDRAWN'),
            'an application cannot take that step');
        PERFORM scholarships_refuse_if(
            OLD.state IN ('APPROVED', 'DECLINED') AND NEW.state NOT IN ('APPROVED', 'DECLINED')
            AND NEW.current_material_revision = OLD.current_material_revision,
            'reopening a decision starts a new case');
        IF NEW.effective_decision_id IS NOT NULL
           AND NEW.effective_decision_id IS DISTINCT FROM OLD.effective_decision_id THEN
            SELECT d.outcome, d.source, d.revision_number, d.application_id INTO decision
            FROM scholarships_scholarshipdecision d WHERE d.id = NEW.effective_decision_id;
            PERFORM scholarships_refuse_if(
                (decision.application_id, decision.outcome, decision.revision_number)
                IS DISTINCT FROM (NEW.id, NEW.state, NEW.current_revision)
                OR (OLD.state <> 'DECISION_READY' AND decision.source <> 'HISTORICAL_IMPORT'),
                'the outcome comes from the decision on the current case');
        END IF;
    END IF;

    -- Being started and being sent both happen while the cycle is open; answering a request for information does not.
    IF TG_OP = 'INSERT' OR (OLD.state = 'DRAFT' AND NEW.state = 'SUBMITTED') THEN
        SELECT c.state, c.opens_on, c.closes_on INTO cycle
        FROM scholarships_scholarshipcycle c WHERE c.id = NEW.cycle_id FOR SHARE;
        PERFORM scholarships_refuse_if(
            CASE WHEN NEW.source = 'HISTORICAL_IMPORT' THEN cycle.state NOT IN ('OPEN', 'CLOSED')
                 ELSE cycle.state <> 'OPEN' OR (now() AT TIME ZONE 'Africa/Nairobi')::date
                      NOT BETWEEN COALESCE(cycle.opens_on, '-infinity') AND COALESCE(cycle.closes_on, 'infinity')
            END IS DISTINCT FROM false,
            'this cycle is not taking applications');
    END IF;

    PERFORM scholarships_refuse_if(
        NEW.state = 'DECISION_READY'
        AND NOT app_scholarship_case_is_ready(NEW.id, NEW.cycle_id, NEW.current_material_revision),
        'this case is not ready for a decision');
"""

GUARD_REVISION = """
    PERFORM scholarships_refuse_if(
        NEW.created_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
    SELECT a.current_revision, a.current_material_revision, a.course_label INTO app
    FROM scholarships_scholarshipapplication a WHERE a.id = NEW.application_id;
    PERFORM scholarships_refuse_if(
        (NEW.revision_number, NEW.is_material, NEW.course_label_snapshot)
        IS DISTINCT FROM (app.current_revision, app.current_material_revision = NEW.revision_number, app.course_label)
        OR (NEW.kind = 'INITIAL') <> (NEW.revision_number = 1),
        'a revision records the application as it stands');
"""

GUARD_CHECKLIST = """
    SELECT a.state INTO app_state FROM scholarships_scholarshipapplication a
    WHERE a.id = NEW.application_id FOR NO KEY UPDATE;
    PERFORM scholarships_refuse_if(
        app_state IS NULL OR app_state IN ('APPROVED', 'DECLINED', 'WITHDRAWN'),
        'a finished application does not change');
    IF TG_OP = 'UPDATE' THEN
        PERFORM scholarships_refuse_if(
            (NEW.id, NEW.application_id, NEW.item_key, NEW.is_required)
            IS DISTINCT FROM (OLD.id, OLD.application_id, OLD.item_key, OLD.is_required),
            'this part of the record never changes');
    END IF;
    PERFORM scholarships_refuse_if(
        NEW.verified_by_id IS NOT NULL
        AND (TG_OP = 'INSERT' OR (NEW.verified_by_id, NEW.verified_at, NEW.status, NEW.evidence_ref)
             IS DISTINCT FROM (OLD.verified_by_id, OLD.verified_at, OLD.status, OLD.evidence_ref))
        AND (NEW.verified_by_id IS DISTINCT FROM app_actor_id()
             OR app_scholarship_recusal(NEW.application_id, NEW.verified_by_id)),
        'an item names the impartial person who settled it');
"""

GUARD_CONFLICT = """
    PERFORM scholarships_refuse_if(
        NEW.declared_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
"""

GUARD_ASSIGNMENT = """
    SELECT a.state INTO app_state FROM scholarships_scholarshipapplication a
    WHERE a.id = NEW.application_id FOR NO KEY UPDATE;
    IF TG_OP = 'INSERT' THEN
        PERFORM scholarships_refuse_if(
            NEW.state <> 'ASSIGNED' OR NEW.version <> 1, 'an assignment starts as assigned');
    ELSE
        PERFORM scholarships_refuse_if(
            (NEW.id, NEW.application_id, NEW.reviewer_id)
            IS DISTINCT FROM (OLD.id, OLD.application_id, OLD.reviewer_id),
            'this part of the record never changes');
        PERFORM scholarships_refuse_if(OLD.state = 'CONFLICT_DECLARED', 'a declared conflict is final');
        PERFORM scholarships_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM scholarships_refuse_if(NEW.state = OLD.state, 'an assignment cannot take that step');
    END IF;
    IF NEW.state = 'ASSIGNED' THEN
        PERFORM scholarships_refuse_if(
            NEW.assigned_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM scholarships_refuse_if(
            NEW.reviewer_id = NEW.assigned_by_id, 'nobody assigns themselves');
        PERFORM scholarships_refuse_if(
            app_state IS NULL
            OR app_state NOT IN ('SUBMITTED', 'UNDER_REVIEW', 'NEEDS_INFORMATION', 'DECISION_READY'),
            'this application takes no reviewers');
        PERFORM scholarships_refuse_if(
            app_scholarship_recusal(NEW.application_id, NEW.reviewer_id), 'a reviewer has no conflict of interest');
        PERFORM scholarships_refuse_if(
            (SELECT count(*) FROM scholarships_reviewassignment r
             WHERE r.application_id = NEW.application_id AND r.state = 'ASSIGNED' AND r.id <> NEW.id) >= 10,
            'an application takes at most 10 reviewers');
    ELSIF NEW.state = 'REMOVED' THEN
        PERFORM scholarships_refuse_if(
            NEW.removed_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
    ELSE
        PERFORM scholarships_refuse_if(
            NOT EXISTS (SELECT 1 FROM scholarships_scholarshipconflict c
                        WHERE c.application_id = NEW.application_id AND c.user_id = NEW.reviewer_id),
            'a declared conflict has its own record');
    END IF;
"""

GUARD_REVIEW = """
    PERFORM scholarships_refuse_if(
        NEW.reviewer_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
    SELECT a.state, a.current_revision, a.current_material_revision INTO app
    FROM scholarships_scholarshipapplication a WHERE a.id = NEW.application_id FOR NO KEY UPDATE;
    SELECT r.state INTO assignment_state FROM scholarships_reviewassignment r
    WHERE r.id = NEW.assignment_id AND r.application_id = NEW.application_id AND r.reviewer_id = NEW.reviewer_id;
    PERFORM scholarships_refuse_if(
        assignment_state IS DISTINCT FROM 'ASSIGNED', 'only an assigned reviewer recommends');
    PERFORM scholarships_refuse_if(
        app_scholarship_recusal(NEW.application_id, NEW.reviewer_id), 'a reviewer has no conflict of interest');
    PERFORM scholarships_refuse_if(
        app.state NOT IN ('UNDER_REVIEW', 'DECISION_READY') OR NEW.revision_number <> app.current_revision
        OR NEW.revision_number < app.current_material_revision,
        'a review is of the current case');
    SELECT v.id INTO head FROM scholarships_scholarshipreview v
    WHERE v.assignment_id = NEW.assignment_id ORDER BY v.revision_number DESC LIMIT 1;
    PERFORM scholarships_refuse_if(
        NEW.supersedes_id IS DISTINCT FROM head, 'a review replaces the latest one by the same reviewer');
"""

GUARD_DECISION = """
    SELECT a.state, a.source, a.cycle_id, a.current_revision, a.current_material_revision INTO app
    FROM scholarships_scholarshipapplication a WHERE a.id = NEW.application_id FOR NO KEY UPDATE;
    IF NEW.source = 'PORTAL' THEN
        PERFORM scholarships_refuse_if(
            NEW.decided_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM scholarships_refuse_if(
            app.state IS DISTINCT FROM 'DECISION_READY' OR NEW.revision_number <> app.current_revision
            OR NOT app_scholarship_case_is_ready(NEW.application_id, app.cycle_id, app.current_material_revision),
            'only the current case, when ready, is decided');
        PERFORM scholarships_refuse_if(
            NOT EXISTS (SELECT 1 FROM scholarships_scholarshipreview v
                        WHERE v.id = NEW.supporting_review_id AND v.application_id = NEW.application_id)
            OR NOT app_scholarship_review_counts(NEW.supporting_review_id, app.current_material_revision),
            'a decision rests on a current recommendation');
        PERFORM scholarships_refuse_if(
            EXISTS (SELECT 1 FROM scholarships_scholarshipreview v
                    WHERE v.application_id = NEW.application_id AND v.reviewer_id = NEW.decided_by_id
                      AND v.revision_number >= app.current_material_revision),
            'whoever reviewed the case does not decide it');
        PERFORM scholarships_refuse_if(
            app_scholarship_recusal(NEW.application_id, NEW.decided_by_id),
            'whoever decides has no conflict of interest');
    ELSE
        PERFORM scholarships_refuse_if(
            caller_system <> 'on' OR app.source IS DISTINCT FROM 'HISTORICAL_IMPORT',
            'only an import records an earlier decision');
    END IF;
    SELECT d.id INTO head FROM scholarships_scholarshipdecision d
    WHERE d.application_id = NEW.application_id ORDER BY d.revision_number DESC LIMIT 1;
    PERFORM scholarships_refuse_if(NEW.supersedes_id IS DISTINCT FROM head, 'a decision replaces the latest one');
"""

GUARD_AWARD = """
    SELECT a.state, a.effective_decision_id, d.outcome INTO app
    FROM scholarships_scholarshipapplication a
    LEFT JOIN scholarships_scholarshipdecision d ON d.id = a.effective_decision_id
    WHERE a.id = NEW.application_id FOR NO KEY UPDATE OF a;
    IF TG_OP = 'INSERT' THEN
        PERFORM scholarships_refuse_if(
            NEW.created_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM scholarships_refuse_if(
            NEW.state <> 'PENDING_ACTIVATION' OR NEW.version <> 1, 'an award starts as pending activation');
        PERFORM scholarships_refuse_if(
            (app.state, app.outcome, app.effective_decision_id)
            IS DISTINCT FROM ('APPROVED', 'APPROVED', NEW.effective_decision_id),
            'an award rests on the approval in force');
    ELSE
        PERFORM scholarships_refuse_if(OLD.state IN ('COMPLETED', 'CANCELLED'), 'an ended award does not change');
        PERFORM scholarships_refuse_if(
            (NEW.id, NEW.application_id, NEW.created_by_id, NEW.created_at)
            IS DISTINCT FROM (OLD.id, OLD.application_id, OLD.created_by_id, OLD.created_at),
            'this part of the record never changes');
        PERFORM scholarships_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM scholarships_refuse_if(
            OLD.activated_at IS NOT NULL AND (NEW.activated_at, NEW.amount_minor, NEW.currency)
            IS DISTINCT FROM (OLD.activated_at, OLD.amount_minor, OLD.currency),
            'the first activation fixes the date and the amount');
        PERFORM scholarships_refuse_if(
            NEW.activated_at IS DISTINCT FROM OLD.activated_at AND NEW.state <> 'ACTIVE',
            'only activation sets the activation date');
        PERFORM scholarships_refuse_if(
            NEW.state <> OLD.state AND NOT CASE OLD.state
                WHEN 'PENDING_ACTIVATION' THEN NEW.state IN ('ACTIVE', 'ON_HOLD', 'CANCELLED')
                WHEN 'ACTIVE' THEN NEW.state IN ('ON_HOLD', 'COMPLETED', 'CANCELLED')
                ELSE NEW.state IN (OLD.pre_hold_state, 'CANCELLED')
            END,
            'an award cannot take that step');
        PERFORM scholarships_refuse_if(
            NEW.state = 'ON_HOLD' AND CASE OLD.state
                WHEN 'ON_HOLD' THEN (NEW.pre_hold_state, NEW.hold_kind) <> (OLD.pre_hold_state, OLD.hold_kind)
                ELSE NEW.pre_hold_state <> OLD.state
            END,
            'a hold remembers where the award was');
        PERFORM scholarships_refuse_if(
            (NEW.effective_decision_id <> OLD.effective_decision_id
             OR (NEW.state <> OLD.state AND NEW.state IN ('PENDING_ACTIVATION', 'ACTIVE', 'COMPLETED')))
            AND (app.state, app.outcome, app.effective_decision_id)
            IS DISTINCT FROM ('APPROVED', 'APPROVED', NEW.effective_decision_id),
            'an award rests on the approval in force');
    END IF;
"""

GUARD_TRANSITION = """
    PERFORM scholarships_refuse_if(
        NEW.actor_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
    SELECT a.state INTO award_state FROM scholarships_scholarshipaward a WHERE a.id = NEW.award_id FOR NO KEY UPDATE;
    SELECT t.sequence, t.to_state INTO latest FROM scholarships_awardtransition t
    WHERE t.award_id = NEW.award_id ORDER BY t.sequence DESC LIMIT 1;
    PERFORM scholarships_refuse_if(
        (NEW.sequence, NEW.from_state, NEW.to_state)
        IS DISTINCT FROM (COALESCE(latest.sequence, 0) + 1, COALESCE(latest.to_state, ''), award_state),
        'award history follows the award step by step');
"""

# A decision nobody applied would use up its revision's only place in the history for good.
CHECK_DECISION_APPLIED = """
    PERFORM scholarships_refuse_if(
        NOT EXISTS (SELECT 1 FROM scholarships_scholarshipapplication a
                    WHERE a.id = NEW.application_id AND a.effective_decision_id = NEW.id),
        'a decision takes effect when it is recorded');
"""

# A graduate's access is named by the code of their beneficiary record and has its id, so that erasing the person
# leaves no name in the registry, nor in the grants and invitations that repeat it.
GUARD_GRADUATE_SCOPE = """
    PERFORM scholarships_refuse_if(
        (NEW.kind = 'GRADUATE' AND NOT EXISTS (
            SELECT 1 FROM beneficiaries_beneficiary b WHERE b.id = NEW.id AND b.kh_code = NEW.name
        )) OR (TG_OP = 'UPDATE' AND OLD.kind = 'GRADUATE' AND NEW.kind <> 'GRADUATE'),
        'access as a graduate has the id and the code of their beneficiary record');
"""

# (table, function, events, variables, body)
GUARDS = [
    (SCOPE, "scholarships_guard_graduate_scope", "INSERT OR UPDATE", "", GUARD_GRADUATE_SCOPE),
    (CYCLE, "scholarships_guard_cycle", "INSERT OR UPDATE", "", GUARD_CYCLE),
    (
        APPLICATION,
        "scholarships_guard_application",
        "INSERT OR UPDATE",
        "cycle record; decision record; predecessor record;",
        GUARD_APPLICATION,
    ),
    (REVISION, "scholarships_guard_revision", "INSERT", "app record;", GUARD_REVISION),
    (CHECKLIST, "scholarships_guard_checklist", "INSERT OR UPDATE", "app_state text;", GUARD_CHECKLIST),
    (CONFLICT, "scholarships_guard_conflict", "INSERT", "", GUARD_CONFLICT),
    (ASSIGNMENT, "scholarships_guard_assignment", "INSERT OR UPDATE", "app_state text;", GUARD_ASSIGNMENT),
    (REVIEW, "scholarships_guard_review", "INSERT", "app record; assignment_state text; head uuid;", GUARD_REVIEW),
    (DECISION, "scholarships_guard_decision", "INSERT", "app record; head uuid;", GUARD_DECISION),
    (AWARD, "scholarships_guard_award", "INSERT OR UPDATE", "app record;", GUARD_AWARD),
    (TRANSITION, "scholarships_guard_transition", "INSERT", "award_state text; latest record;", GUARD_TRANSITION),
]


def _guard(name: str, variables: str, body: str) -> str:
    """A trigger function that reads with system rights and hands the caller's setting back."""
    return f"""
    CREATE OR REPLACE FUNCTION {name}() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        {variables}
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        {body}
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN NEW;
    END;
    $$
    """


def _policy(table: str, name: str, command: str, condition: str) -> str:
    clauses = {
        "SELECT": f"USING ({condition})",
        "INSERT": f"WITH CHECK ({condition})",
        "UPDATE": f"USING ({condition}) WITH CHECK ({condition})",
    }
    return f"CREATE POLICY {table}_{name} ON {table} FOR {command} {clauses[command]}"


FORWARD_SQL = [
    *HELPERS,
    *GUARD_HELPERS,
    *(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC" for signature in PRIVATE_HELPERS),
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{name} FOREIGN KEY ({columns}) "
        f"REFERENCES {target} ({target_columns}) DEFERRABLE INITIALLY DEFERRED"
        for table, name, columns, target, target_columns in COMPOSITE_KEYS
    ),
    *(_guard(name, variables, body) for _, name, _, variables, body in GUARDS),
    *(
        f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    _guard("scholarships_check_decision_applied", "", CHECK_DECISION_APPLIED),
    f"CREATE CONSTRAINT TRIGGER scholarships_decision_applied AFTER INSERT ON {DECISION} "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION scholarships_check_decision_applied()",
    *(statement for table in APPEND_ONLY for statement in append_only_sql(table)[0]),
    *(_policy(*policy) for policy in POLICIES),
    *(f"ALTER TABLE {table} {mode} ROW LEVEL SECURITY" for table in TABLES for mode in ("ENABLE", "FORCE")),
]
REVERSE_SQL = [
    *(f"ALTER TABLE {table} {mode} ROW LEVEL SECURITY" for table in TABLES for mode in ("NO FORCE", "DISABLE")),
    *(f"DROP POLICY IF EXISTS {table}_{name} ON {table}" for table, name, _, _ in POLICIES),
    *(statement for table in APPEND_ONLY for statement in append_only_sql(table)[1]),
    f"DROP TRIGGER IF EXISTS scholarships_decision_applied ON {DECISION}",
    "DROP FUNCTION IF EXISTS scholarships_check_decision_applied()",
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, _, _, _ in GUARDS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, _, _, _ in GUARDS),
    *(
        f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {table}_{name}"
        for table, name, _, _, _ in reversed(COMPOSITE_KEYS)
    ),
    "DROP FUNCTION IF EXISTS scholarships_refuse_if(boolean, text)",
    *(f"DROP FUNCTION IF EXISTS {signature}" for signature in HELPER_SIGNATURES),
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("scholarships", "0001_initial"),
        ("identity", "0010_idempotency_needs_usable_account"),
        ("beneficiaries", "0003_row_access_and_guards"),
        ("platform", "0005_generic_append_only_guard"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
