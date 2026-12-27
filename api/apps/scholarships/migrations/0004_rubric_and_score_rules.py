"""Who may read rules, scores and requests to look again, and which of them may be written, enforced by the database.

Scores are read through one lookup that changes no setting: it asks what the caller's chosen grant opens, whether the
cycle belongs to a committee they sit on, whether they have a tie to the applicant, and what the cycle's visibility
allows. Anyone it cannot place reads nothing. The guards apply to the server's own work too.
"""

from __future__ import annotations

from collections.abc import Sequence

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import append_only_sql
from apps.platform.db.guards import guard_sql, refuse_if_sql
from apps.platform.db.row_policies import (
    Policy,
    holds_org_wide,
    owner_reads_sql,
    restrict_function_sql,
    role_array,
    secure_table,
)

CYCLE = "scholarships_scholarshipcycle"
APPLICATION = "scholarships_scholarshipapplication"
REVISION = "scholarships_scholarshiprevision"
CHECKLIST = "scholarships_applicationchecklistitem"
ASSIGNMENT = "scholarships_reviewassignment"
REVIEW = "scholarships_scholarshipreview"
DECISION = "scholarships_scholarshipdecision"
CONFLICT = "scholarships_scholarshipconflict"
RUBRIC = "scholarships_rubricversion"
AMENDMENT = "scholarships_rubricamendmentrequest"
ATTESTATION = "scholarships_beneficiaryfactattestation"
SNAPSHOT = "scholarships_applicationfactsnapshot"
EVALUATION = "scholarships_eligibilityevaluation"
CONTEST = "scholarships_eligibilitycontestrequest"
APPEND_ONLY = (ATTESTATION, SNAPSHOT, EVALUATION)

# Fixed copies, so this migration never changes meaning; tests compare them with the policy and the catalog.
STAFF_READERS = (
    "System Admin",
    "Leadership coordinator",
    "Records steward",
    "Scholarship coordinator",
    "Scholarship approver",
)
SCORE_READERS = tuple(name for name in STAFF_READERS if name != "Records steward")
MANAGERS = ("System Admin", "Leadership coordinator", "Scholarship coordinator")
RECOMMENDERS = ("System Admin", "Scholarship reviewer", "Scholarship coordinator", "Scholarship approver")
COMMITTEE_MEMBERS = ("Committee member", "Finance officer", "Finance approver", "Committee observer")
FACT_KEYS = (
    "attestation.admission_confirmed",
    "attestation.community_service_hours",
    "attestation.fee_need_band",
    "attestation.household_income_band",
    "beneficiary.county_code",
    "beneficiary.is_minor",
    "beneficiary.stage",
    "beneficiary.status",
    "documents.required_count_verified",
    "education.attendance_pct_x100",
    "education.latest_term_mean_points_x100",
    "scholarships.active_award_exists",
    "scholarships.prior_award_count",
    "school.school_type",
    "survey.fee_support",
    "survey.household_size",
    "survey.siblings_in_school",
    "survey.study_mode",
)
# Key, kind of value, and the smallest and largest number or the values allowed.
ATTESTABLE = (
    ("education.attendance_pct_x100", "integer", 0, 10_000, ()),
    ("attestation.fee_need_band", "enum", 0, 0, ("none", "partial", "full")),
    ("attestation.household_income_band", "enum", 0, 0, ("band_1", "band_2", "band_3", "band_4", "band_5")),
    ("attestation.admission_confirmed", "boolean", 0, 0, ()),
    ("attestation.community_service_hours", "integer", 0, 5000, ()),
    ("survey.household_size", "integer", 1, 40, ()),
    ("survey.siblings_in_school", "integer", 0, 20, ()),
    ("survey.fee_support", "enum", 0, 0, ("none", "partial", "full")),
    ("survey.study_mode", "enum", 0, 0, ("full_time", "part_time")),
)
TIE_BREAKERS = '["total_score_bps:desc", "verified_parameter_count:desc", "submitted_at:asc", "application_id:asc"]'
MAX_CODED_LENGTH = 32
REFUSE = "scholarships_refuse_unless_clear"

_DEFINER = "LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
_PLAIN = "LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, public, pg_temp"
CAN_READ = "scholarships_actor_can_read_evaluation(uuid)"
OWN_CYCLE_CONFLICT = "scholarships_actor_has_cycle_conflict(uuid)"
OWN_PART = "scholarships_actor_took_part(uuid)"
OWN_PERSON_CONFLICT = "scholarships_actor_has_person_conflict(uuid)"


def _array(values: Sequence[str]) -> str:
    return "ARRAY[" + ", ".join(f"'{value}'" for value in values) + "]::text[]"


def _attestable_rows() -> str:
    return ", ".join(
        f"('{key}', '{kind}', {least}, {most}, {_array(allowed)})" for key, kind, least, most, allowed in ATTESTABLE
    )


_BLANKS = {
    "@DEFINER@": _DEFINER,
    "@PLAIN@": _PLAIN,
    "@REFUSE@": REFUSE,
    "@TIE_BREAKERS@": TIE_BREAKERS,
    "@COMMITTEE_MEMBERS@": _array(COMMITTEE_MEMBERS),
    "@MANAGERS@": role_array(MANAGERS),
    "@RECOMMENDERS@": role_array(RECOMMENDERS),
    "@SCORE_READERS@": role_array(SCORE_READERS),
    "@SCORE_READER_NAMES@": _array(SCORE_READERS),
    "@FACT_KEYS@": _array(FACT_KEYS),
    "@MAX_CODED_LENGTH@": str(MAX_CODED_LENGTH),
    "@ATTESTABLE@": _attestable_rows(),
    "@SCORE_FIELDS@": _array(["param_id", "points_bps", "weight_bps", "missing_policy_applied", "reason_code"]),
    "@SET_BY_FREEZING@": _array(["status", "frozen_at", "frozen_by_id", "updated_at"]),
    "@SET_BY_REPLACING@": _array(["status", "updated_at"]),
    "@SET_BY_APPROVING@": _array(["state", "approved_by_id", "approved_at", "version"]),
    "@SET_BY_ANSWERING@": _array(["state", "adjudicated_by_id", "adjudicated_at", "sealed_resolution_note", "version"]),
}


def _filled_in(statement: str) -> str:
    for blank, value in _BLANKS.items():
        statement = statement.replace(blank, value)
    return statement


# (signature, statement)
LOOKUPS = [
    # The records that are this person: those they were ever given a graduate's or guardian's access to, and those
    # linked to their account, each named by the record kept after a merge.
    (
        "scholarships_records_of(uuid)",
        """
    CREATE FUNCTION scholarships_records_of(person uuid) RETURNS SETOF uuid
    @DEFINER@ AS $$
        SELECT COALESCE(b.merged_into_id, b.id) FROM beneficiaries_beneficiary b WHERE b.user_id = person
        UNION
        SELECT COALESCE(b.merged_into_id, b.id) FROM beneficiaries_beneficiary b
        JOIN identity_rolegrant g ON g.scope_id = b.id
        WHERE g.user_id = person AND g.scope_type = 'GRADUATE' AND g.role IN ('Graduate', 'Guardian proxy')
    $$
    """,
    ),
    # A record nobody knows counts as linked.
    (
        "scholarships_is_linked(uuid, uuid)",
        """
    CREATE FUNCTION scholarships_is_linked(target_beneficiary uuid, person uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT COALESCE((
            SELECT COALESCE(b.merged_into_id, b.id) IN (SELECT scholarships_records_of(person))
            FROM beneficiaries_beneficiary b WHERE b.id = target_beneficiary
        ), true)
    $$
    """,
    ),
    (
        "scholarships_has_case_conflict(uuid, uuid)",
        """
    CREATE FUNCTION scholarships_has_case_conflict(target_application uuid, person uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT COALESCE((
            SELECT scholarships_is_linked(a.beneficiary_id, person) OR EXISTS (
                SELECT 1 FROM scholarships_scholarshipconflict c
                WHERE c.application_id = a.id AND c.user_id = person)
            FROM scholarships_scholarshipapplication a WHERE a.id = target_application
        ), true)
    $$
    """,
    ),
    # A conflict declared on any application is with the person, whichever of their merged records it is under.
    (
        "scholarships_has_person_conflict(uuid, uuid)",
        """
    CREATE FUNCTION scholarships_has_person_conflict(target_beneficiary uuid, person uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT scholarships_is_linked(target_beneficiary, person) OR EXISTS (
            SELECT 1 FROM scholarships_scholarshipconflict c
            JOIN scholarships_scholarshipapplication a ON a.id = c.application_id
            JOIN beneficiaries_beneficiary theirs ON theirs.id = a.beneficiary_id
            JOIN beneficiaries_beneficiary about ON about.id = target_beneficiary
            WHERE c.user_id = person
              AND COALESCE(theirs.merged_into_id, theirs.id) = COALESCE(about.merged_into_id, about.id))
    $$
    """,
    ),
    (
        OWN_PERSON_CONFLICT,
        """
    CREATE FUNCTION scholarships_actor_has_person_conflict(target_beneficiary uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT app_actor_id() IS NULL OR scholarships_has_person_conflict(target_beneficiary, app_actor_id())
    $$
    """,
    ),
    (
        "scholarships_has_cycle_conflict(uuid, uuid)",
        """
    CREATE FUNCTION scholarships_has_cycle_conflict(target_cycle uuid, person uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT person IS NULL OR EXISTS (
            SELECT 1 FROM scholarships_scholarshipapplication a
            JOIN scholarships_scholarshipconflict c ON c.application_id = a.id
            WHERE a.cycle_id = target_cycle AND c.user_id = person
        ) OR EXISTS (
            SELECT 1 FROM scholarships_scholarshipapplication a
            JOIN beneficiaries_beneficiary b ON b.id = a.beneficiary_id
            WHERE a.cycle_id = target_cycle
              AND COALESCE(b.merged_into_id, b.id) IN (SELECT scholarships_records_of(person))
        )
    $$
    """,
    ),
    (
        OWN_CYCLE_CONFLICT,
        """
    CREATE FUNCTION scholarships_actor_has_cycle_conflict(target_cycle uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT NOT app_works_on_scholarships() OR scholarships_has_cycle_conflict(target_cycle, app_actor_id())
    $$
    """,
    ),
    # Whoever was asked to review a case, decided it, or put anything on record that it is judged by neither answers a
    # request about its result nor reads one: the request says what the result was, which a reviewer may not know yet.
    # Reopening a decided case is left out, because that is how the person answering a request has it judged again.
    (
        "scholarships_took_part(uuid, uuid)",
        """
    CREATE FUNCTION scholarships_took_part(target_application uuid, person uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT EXISTS (
            SELECT 1 FROM scholarships_reviewassignment r
            WHERE r.application_id = target_application AND r.reviewer_id = person
        ) OR EXISTS (
            SELECT 1 FROM scholarships_scholarshipdecision d
            WHERE d.application_id = target_application AND d.decided_by_id = person
        ) OR EXISTS (
            SELECT 1 FROM scholarships_scholarshipapplication a
            WHERE a.id = target_application AND a.created_by_id = person
        ) OR EXISTS (
            SELECT 1 FROM scholarships_scholarshiprevision v
            WHERE v.application_id = target_application AND v.created_by_id = person AND v.kind <> 'RECONSIDERATION'
        ) OR EXISTS (
            SELECT 1 FROM scholarships_applicationchecklistitem i
            WHERE i.application_id = target_application AND i.verified_by_id = person
        ) OR EXISTS (
            SELECT 1 FROM scholarships_scholarshipapplication a
            JOIN beneficiaries_beneficiary applicant ON applicant.id = a.beneficiary_id
            JOIN scholarships_beneficiaryfactattestation t ON t.attested_by_id = person
            JOIN beneficiaries_beneficiary about ON about.id = t.beneficiary_id
            WHERE a.id = target_application
              AND COALESCE(applicant.merged_into_id, applicant.id) = COALESCE(about.merged_into_id, about.id)
        )
    $$
    """,
    ),
    (
        OWN_PART,
        """
    CREATE FUNCTION scholarships_actor_took_part(target_application uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT app_actor_id() IS NULL OR scholarships_took_part(target_application, app_actor_id())
    $$
    """,
    ),
    # Access that opens scores, held at any time since the first one was given. Requests to look again tell the
    # result to whoever may answer them, so this asks about every such role whichever of the closed settings holds.
    (
        "scholarships_may_know_score(uuid, uuid)",
        """
    CREATE FUNCTION scholarships_may_know_score(target_application uuid, person uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT EXISTS (
            SELECT 1
            FROM scholarships_scholarshipapplication a
            JOIN scholarships_scholarshipcycle c ON c.id = a.cycle_id
            JOIN scholarships_eligibilityevaluation e ON e.application_id = a.id AND e.evaluation_sequence = 1
            JOIN identity_rolegrant g ON g.user_id = person
            WHERE a.id = target_application
              AND c.score_visibility_policy <> 'visible_to_assigned_reviewers'
              AND g.scope_type = 'ORGANIZATION' AND g.role = ANY (@SCORE_READER_NAMES@)
              AND g.valid_from <= statement_timestamp()
              AND (g.revoked_at IS NULL OR g.revoked_at > e.evaluated_at)
              AND (g.valid_until IS NULL OR g.valid_until > e.evaluated_at))
    $$
    """,
    ),
    # Someone asked to review reads no score before their own recommendation on the case as it stands, whatever other
    # role they hold, unless the cycle shows scores to its reviewers. A seat on the committee that owns the cycle only
    # ever narrows what the chosen grant opens.
    (
        CAN_READ,
        """
    CREATE FUNCTION scholarships_actor_can_read_evaluation(target_application uuid) RETURNS boolean
    @DEFINER@ AS $$
        SELECT app_active_grant_id() IS NOT NULL AND app_actor_id() IS NOT NULL AND EXISTS (
            SELECT 1
            FROM scholarships_scholarshipapplication a
            JOIN scholarships_scholarshipcycle c ON c.id = a.cycle_id
            CROSS JOIN LATERAL (
                SELECT EXISTS (
                    SELECT 1 FROM scholarships_reviewassignment r
                    WHERE r.application_id = a.id AND r.reviewer_id = app_actor_id() AND r.state = 'ASSIGNED'
                ) AS assigned, EXISTS (
                    SELECT 1 FROM scholarships_scholarshipreview v
                    WHERE v.application_id = a.id AND v.reviewer_id = app_actor_id()
                      AND v.revision_number >= a.current_material_revision
                ) AS recommended
            ) mine
            WHERE a.id = target_application
              AND (c.owner_committee_id IS NULL OR EXISTS (
                SELECT 1 FROM identity_rolegrant g
                WHERE g.user_id = app_actor_id() AND g.scope_type = 'COMMITTEE'
                  AND g.scope_id = c.owner_committee_id AND NOT g.is_resource_pinned
                  AND g.role = ANY (@COMMITTEE_MEMBERS@)
                  AND g.revoked_at IS NULL AND g.valid_from <= statement_timestamp()
                  AND (g.valid_until IS NULL OR g.valid_until > statement_timestamp())
              ))
              AND NOT scholarships_has_case_conflict(a.id, app_actor_id())
              AND CASE
                WHEN mine.assigned AND NOT mine.recommended
                    AND c.score_visibility_policy <> 'visible_to_assigned_reviewers' THEN false
                WHEN c.score_visibility_policy = 'coordinator_triage_only'
                    THEN app_has_org_grant(@MANAGERS@)
                WHEN mine.assigned THEN app_has_org_grant(@RECOMMENDERS@)
                ELSE app_has_org_grant(@SCORE_READERS@)
              END
        )
    $$
    """,
    ),
    (
        "scholarships_names_unlisted_fact(jsonb)",
        """
    CREATE FUNCTION scholarships_names_unlisted_fact(rules jsonb) RETURNS boolean
    @PLAIN@ AS $$
        SELECT EXISTS (
            SELECT 1 FROM jsonb_path_query(rules, 'lax $.**.fact') named
            WHERE jsonb_typeof(named) <> 'string' OR (named #>> '{}') <> ALL (@FACT_KEYS@)
        )
    $$
    """,
    ),
    (
        "scholarships_rules_are_sound(jsonb, jsonb)",
        """
    CREATE FUNCTION scholarships_rules_are_sound(gates jsonb, parameters jsonb) RETURNS boolean
    @PLAIN@ AS $$
        SELECT CASE
            WHEN jsonb_typeof(gates) <> 'object' OR jsonb_typeof(parameters) <> 'array' THEN false
            WHEN jsonb_array_length(parameters) NOT BETWEEN 1 AND 20 THEN false
            WHEN scholarships_names_unlisted_fact(gates) OR scholarships_names_unlisted_fact(parameters) THEN false
            WHEN NOT jsonb_path_exists(gates, 'lax $.**.fact') THEN false
            ELSE (
                SELECT bool_and(
                        jsonb_typeof(p -> 'fact') IS NOT DISTINCT FROM 'string'
                        AND NOT (starts_with(p ->> 'fact', 'survey.')
                            AND p ->> 'missing_policy' IS NOT DISTINCT FROM 'PROPORTIONAL_RENORMALIZE')
                        AND COALESCE(p ->> 'weight_bps', '') ~ '^[1-9][0-9]{0,4}$')
                    AND sum(CASE WHEN COALESCE(p ->> 'weight_bps', '') ~ '^[1-9][0-9]{0,4}$'
                            THEN (p ->> 'weight_bps')::integer END) = 10000
                    AND count(DISTINCT p ->> 'param_id') = jsonb_array_length(parameters)
                FROM jsonb_array_elements(parameters) p)
        END
    $$
    """,
    ),
    (
        "scholarships_attested_value_fits(text, jsonb)",
        """
    CREATE FUNCTION scholarships_attested_value_fits(attested_key text, coded jsonb) RETURNS boolean
    @PLAIN@ AS $$
        SELECT length(coded::text) <= @MAX_CODED_LENGTH@ AND EXISTS (
            SELECT 1 FROM (VALUES @ATTESTABLE@) AS spec(key, kind, least, most, allowed)
            WHERE spec.key = attested_key AND CASE spec.kind
                WHEN 'boolean' THEN jsonb_typeof(coded) = 'boolean'
                WHEN 'enum' THEN jsonb_typeof(coded) = 'string' AND (coded #>> '{}') = ANY (spec.allowed)
                ELSE CASE WHEN jsonb_typeof(coded) = 'number' AND coded::text ~ '^[0-9]{1,6}$'
                     THEN (coded::text)::integer BETWEEN spec.least AND spec.most ELSE false END
            END)
    $$
    """,
    ),
    # Codes and whole numbers only, for exactly the parameters of the rules, so no applicant's detail is left here.
    (
        "scholarships_scores_are_coded(jsonb, jsonb)",
        """
    CREATE FUNCTION scholarships_scores_are_coded(scores jsonb, parameters jsonb) RETURNS boolean
    @PLAIN@ AS $$
        SELECT CASE WHEN jsonb_typeof(scores) <> 'array' THEN false ELSE (
            SELECT ARRAY(SELECT s ->> 'param_id' FROM jsonb_array_elements(scores) WITH ORDINALITY e(s, n) ORDER BY n)
                 = ARRAY(SELECT p ->> 'param_id' FROM jsonb_array_elements(parameters) WITH ORDINALITY e(p, n)
                         ORDER BY n)
        ) AND NOT EXISTS (
            SELECT 1 FROM jsonb_array_elements(scores) s
            WHERE (CASE WHEN jsonb_typeof(s) <> 'object' THEN false ELSE
                s - @SCORE_FIELDS@
                    = '{}'::jsonb
                AND jsonb_typeof(s -> 'points_bps') = 'number' AND (s ->> 'points_bps') ~ '^([0-9]{1,4}|10000)$'
                AND jsonb_typeof(s -> 'weight_bps') = 'number' AND (s ->> 'weight_bps') ~ '^([0-9]{1,4}|10000)$'
                AND (s -> 'missing_policy_applied') IN ('null'::jsonb, '"REQUIRE_VERIFICATION"'::jsonb,
                     '"PROPORTIONAL_RENORMALIZE"'::jsonb, '"ZERO_POINTS"'::jsonb)
                AND (s -> 'reason_code') IN ('"SCORED"'::jsonb, '"MISSING"'::jsonb)
            END) IS NOT TRUE
        ) END
    $$
    """,
    ),
    (
        "scholarships_reasons_are_coded(jsonb)",
        """
    CREATE FUNCTION scholarships_reasons_are_coded(reasons jsonb) RETURNS boolean
    @PLAIN@ AS $$
        SELECT CASE WHEN jsonb_typeof(reasons) <> 'array' THEN false ELSE NOT EXISTS (
            SELECT 1 FROM jsonb_array_elements(reasons) r
            WHERE jsonb_typeof(r) <> 'string'
               OR split_part(r #>> '{}', ':', 1) <> ALL (@FACT_KEYS@)
               OR split_part(r #>> '{}', ':', 2) NOT IN ('NOT_MET', 'MISSING')
               OR split_part(r #>> '{}', ':', 3) <> ''
        ) END
    $$
    """,
    ),
]

GUARD_CYCLE_LIFECYCLE = """
    IF TG_OP = 'INSERT' OR NEW.owner_committee_id IS DISTINCT FROM OLD.owner_committee_id THEN
        PERFORM @REFUSE@(
            NEW.owner_committee_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM workspaces_committeeworkspace w
                WHERE w.id = NEW.owner_committee_id AND w.archived_at IS NULL AND NOT w.is_safeguarding_compartment),
            'a cycle belongs to a standing committee that handles no safeguarding');
    END IF;
    IF TG_OP = 'INSERT' THEN
        PERFORM @REFUSE@(NEW.active_rubric_version_id IS NOT NULL, 'a cycle gets its rules when it opens');
        RETURN NEW;
    END IF;
    IF OLD.state = 'DRAFT' AND NEW.state = 'OPEN' THEN
        SELECT r.cycle_id, r.status, r.contributor_user_ids INTO rubric
        FROM scholarships_rubricversion r WHERE r.id = NEW.active_rubric_version_id;
        PERFORM @REFUSE@(
            NEW.active_rubric_version_id IS NULL OR NEW.opened_by_id IS NULL OR NEW.opened_at IS NULL,
            'a cycle opens with rules, by someone, at a time');
        PERFORM @REFUSE@(
            NEW.opened_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM @REFUSE@(
            rubric.cycle_id <> NEW.id OR rubric.status <> 'frozen', 'a cycle opens with its own settled rules');
        PERFORM @REFUSE@(
            NEW.opened_by_id::text = ANY (ARRAY(SELECT jsonb_array_elements_text(rubric.contributor_user_ids))),
            'nobody opens a cycle on rules they wrote');
        PERFORM @REFUSE@(
            scholarships_has_cycle_conflict(NEW.id, NEW.opened_by_id),
            'whoever opens a cycle has no conflict of interest in it');
    ELSE
        PERFORM @REFUSE@(
            (NEW.opened_by_id, NEW.opened_at) IS DISTINCT FROM (OLD.opened_by_id, OLD.opened_at),
            'who opened a cycle never changes');
        IF NEW.active_rubric_version_id IS DISTINCT FROM OLD.active_rubric_version_id THEN
            SELECT r.cycle_id, r.status, r.amendment_id, r.version_number INTO rubric
            FROM scholarships_rubricversion r WHERE r.id = NEW.active_rubric_version_id;
            PERFORM @REFUSE@(
                OLD.active_rubric_version_id IS NULL OR rubric.cycle_id <> NEW.id OR rubric.status <> 'frozen'
                OR rubric.amendment_id IS NULL OR rubric.version_number <= (
                    SELECT r.version_number FROM scholarships_rubricversion r WHERE r.id = OLD.active_rubric_version_id),
                'rules in force change only through an approved amendment');
        END IF;
    END IF;
    PERFORM @REFUSE@(
        OLD.state <> 'DRAFT' AND (NEW.score_visibility_policy, NEW.owner_committee_id)
        IS DISTINCT FROM (OLD.score_visibility_policy, OLD.owner_committee_id),
        'who reads the scores settles when a cycle opens');
"""

GUARD_RUBRIC = """
    PERFORM @REFUSE@(
        NOT scholarships_rules_are_sound(NEW.gates_ast_json, NEW.parameters_json),
        'rules use listed facts, and their weights add up to 10000');
    PERFORM @REFUSE@(
        NEW.tie_breakers_json <> '@TIE_BREAKERS@'::jsonb, 'equal scores are settled in one fixed order');
    PERFORM @REFUSE@(
        jsonb_typeof(NEW.contributor_user_ids) <> 'array', 'contributors are a list');
    IF TG_OP = 'INSERT' THEN
        PERFORM @REFUSE@(
            NEW.created_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        SELECT c.state, c.active_rubric_version_id INTO cycle
        FROM scholarships_scholarshipcycle c WHERE c.id = NEW.cycle_id;
        IF NEW.status = 'draft' THEN
            PERFORM @REFUSE@(
                cycle.state <> 'DRAFT' OR NEW.amendment_id IS NOT NULL, 'rules are drafted before a cycle opens');
            PERFORM @REFUSE@(
                NOT NEW.contributor_user_ids @> to_jsonb(ARRAY[NEW.created_by_id::text]),
                'whoever writes rules is named among their authors');
        ELSE
            SELECT q.* INTO request FROM scholarships_rubricamendmentrequest q WHERE q.id = NEW.amendment_id;
            PERFORM @REFUSE@(
                NEW.status <> 'frozen' OR request.state <> 'approved' OR request.cycle_id <> NEW.cycle_id
                OR request.base_version_id <> cycle.active_rubric_version_id
                OR request.approved_by_id <> NEW.frozen_by_id OR NEW.frozen_by_id <> app_actor_id()
                OR request.proposed_gates_ast_json <> NEW.gates_ast_json
                OR request.proposed_parameters_json <> NEW.parameters_json
                OR NOT NEW.contributor_user_ids @> to_jsonb(ARRAY[request.proposed_by_id::text]),
                'rules made after a cycle opens are those of an approved amendment');
        END IF;
        RETURN NEW;
    END IF;
    PERFORM @REFUSE@(
        (NEW.id, NEW.cycle_id, NEW.version_number, NEW.amendment_id, NEW.created_by_id, NEW.created_at)
        IS DISTINCT FROM
        (OLD.id, OLD.cycle_id, OLD.version_number, OLD.amendment_id, OLD.created_by_id, OLD.created_at),
        'this part of the record never changes');
    IF OLD.status = 'draft' AND NEW.status = 'draft' THEN
        PERFORM @REFUSE@(
            NEW.version <> OLD.version + 1 OR NOT NEW.contributor_user_ids @> OLD.contributor_user_ids
            OR NOT NEW.contributor_user_ids @> to_jsonb(ARRAY[app_actor_id()::text]),
            'whoever writes rules is named among their authors');
    ELSIF OLD.status = 'draft' AND NEW.status = 'frozen' THEN
        PERFORM @REFUSE@(
            to_jsonb(NEW) - @SET_BY_FREEZING@
            <> to_jsonb(OLD) - @SET_BY_FREEZING@
            OR NEW.frozen_by_id IS DISTINCT FROM app_actor_id()
            OR NEW.contributor_user_ids @> to_jsonb(ARRAY[NEW.frozen_by_id::text]),
            'someone who did not write the rules puts them into force as they are');
    ELSE
        PERFORM @REFUSE@(
            OLD.status <> 'frozen' OR NEW.status <> 'superseded'
            OR to_jsonb(NEW) - @SET_BY_REPLACING@
            <> to_jsonb(OLD) - @SET_BY_REPLACING@,
            'settled rules never change');
    END IF;
"""

GUARD_AMENDMENT = """
    SELECT c.state, c.active_rubric_version_id INTO cycle
    FROM scholarships_scholarshipcycle c WHERE c.id = NEW.cycle_id;
    PERFORM @REFUSE@(
        cycle.state = 'DRAFT' OR cycle.active_rubric_version_id IS NULL
        OR NEW.base_version_id <> cycle.active_rubric_version_id,
        'an amendment changes the rules in force');
    IF TG_OP = 'INSERT' THEN
        PERFORM @REFUSE@(
            NEW.proposed_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM @REFUSE@(NEW.state <> 'proposed' OR NEW.version <> 1, 'an amendment starts as proposed');
        PERFORM @REFUSE@(
            NOT scholarships_rules_are_sound(NEW.proposed_gates_ast_json, NEW.proposed_parameters_json),
            'rules use listed facts, and their weights add up to 10000');
        PERFORM @REFUSE@(
            scholarships_has_cycle_conflict(NEW.cycle_id, NEW.proposed_by_id),
            'whoever amends rules has no conflict of interest in the cycle');
    ELSE
        PERFORM @REFUSE@(
            OLD.state <> 'proposed' OR NEW.state <> 'approved' OR NEW.version <> OLD.version + 1
            OR to_jsonb(NEW) - @SET_BY_APPROVING@
            <> to_jsonb(OLD) - @SET_BY_APPROVING@,
            'an amendment is approved once, as it was proposed');
        PERFORM @REFUSE@(
            NEW.approved_by_id IS DISTINCT FROM app_actor_id() OR NEW.approved_by_id = NEW.proposed_by_id,
            'a second person approves an amendment');
        PERFORM @REFUSE@(
            scholarships_has_cycle_conflict(NEW.cycle_id, NEW.approved_by_id),
            'whoever amends rules has no conflict of interest in the cycle');
    END IF;
"""

GUARD_ATTESTATION = """
    PERFORM @REFUSE@(
        NEW.attested_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
    PERFORM @REFUSE@(
        NOT scholarships_attested_value_fits(NEW.fact_key, NEW.coded_value_json),
        'an attestation gives a listed fact a value the list allows');
    PERFORM @REFUSE@(
        scholarships_has_person_conflict(NEW.beneficiary_id, NEW.attested_by_id),
        'nobody attests a fact about themselves or someone they have a conflict of interest with');
    PERFORM @REFUSE@(
        NEW.effective_on > (now() AT TIME ZONE 'Africa/Nairobi')::date, 'a fact is attested once it is true');
    PERFORM @REFUSE@(
        NEW.source_survey_submission_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM surveys_surveysubmission s
            JOIN beneficiaries_beneficiary theirs ON theirs.id = s.beneficiary_id
            JOIN beneficiaries_beneficiary about ON about.id = NEW.beneficiary_id
            WHERE s.id = NEW.source_survey_submission_id
              AND COALESCE(theirs.merged_into_id, theirs.id) = COALESCE(about.merged_into_id, about.id)),
        'an attestation rests on the same person''s answers');
    PERFORM @REFUSE@(
        starts_with(NEW.fact_key, 'survey.') AND NOT EXISTS (
            SELECT 1 FROM surveys_surveysubmission s
            WHERE s.id = NEW.source_survey_submission_id
              AND s.structured_answers_json ->> split_part(NEW.fact_key, '.', 2) = NEW.coded_value_json #>> '{}'),
        'what someone said in a survey is attested as they said it');
"""

GUARD_BLIND_REVIEW = """
    PERFORM @REFUSE@(
        NEW.state = 'ASSIGNED' AND OLD.state IS DISTINCT FROM 'ASSIGNED'
        AND scholarships_may_know_score(NEW.application_id, NEW.reviewer_id),
        'nobody reviews a case whose score they may have read');
"""

GUARD_OPEN_REQUEST = """
    PERFORM @REFUSE@(
        EXISTS (SELECT 1 FROM scholarships_eligibilitycontestrequest q
                WHERE q.application_id = NEW.application_id AND q.state = 'open'),
        'an open request to look again is answered before a decision');
"""

GUARD_SNAPSHOT = """
    SELECT a.cycle_id, a.current_revision INTO app
    FROM scholarships_scholarshipapplication a WHERE a.id = NEW.application_id;
    SELECT r.cycle_id, r.status INTO rubric FROM scholarships_rubricversion r WHERE r.id = NEW.rubric_version_id;
    PERFORM @REFUSE@(
        NEW.revision <> app.current_revision OR rubric.cycle_id <> app.cycle_id OR rubric.status <> 'frozen',
        'facts are kept for the case as it stands and the rules in force');
"""

GUARD_EVALUATION = """
    SELECT s.application_id, s.revision, s.rubric_version_id INTO snapshot
    FROM scholarships_applicationfactsnapshot s WHERE s.id = NEW.fact_snapshot_id;
    PERFORM @REFUSE@(
        (NEW.application_id, NEW.revision, NEW.rubric_version_id)
        IS DISTINCT FROM (snapshot.application_id, snapshot.revision, snapshot.rubric_version_id),
        'an evaluation rests on the facts kept for it');
    SELECT count(*) AS made, min(e.submitted_at) AS submitted_at INTO earlier
    FROM scholarships_eligibilityevaluation e WHERE e.application_id = NEW.application_id;
    PERFORM @REFUSE@(
        NEW.evaluation_sequence <> earlier.made + 1
        OR NEW.submitted_at <> COALESCE(earlier.submitted_at, NEW.submitted_at),
        'evaluations of an application follow one another');
    PERFORM @REFUSE@(
        NOT scholarships_scores_are_coded(NEW.parameter_scores_json,
            (SELECT r.parameters_json FROM scholarships_rubricversion r WHERE r.id = NEW.rubric_version_id))
        OR NOT scholarships_reasons_are_coded(NEW.gate_reason_codes_json),
        'an evaluation keeps codes and points only');
"""

GUARD_CONTEST = """
    IF TG_OP = 'INSERT' THEN
        PERFORM @REFUSE@(
            NEW.submitted_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM @REFUSE@(
            NEW.state <> 'open' OR NEW.version <> 1 OR NOT app_owns_scholarship_application(NEW.application_id),
            'an applicant asks about their own application');
        PERFORM @REFUSE@(
            NEW.evaluation_id IS DISTINCT FROM (
                SELECT e.id FROM scholarships_eligibilityevaluation e WHERE e.application_id = NEW.application_id
                ORDER BY e.evaluation_sequence DESC LIMIT 1),
            'an applicant asks about their latest result');
    ELSE
        PERFORM @REFUSE@(
            OLD.state <> 'open' OR NEW.state = 'open' OR NEW.version <> OLD.version + 1
            OR to_jsonb(NEW)
                - @SET_BY_ANSWERING@
            <> to_jsonb(OLD)
                - @SET_BY_ANSWERING@,
            'a request is answered once, as it was made');
        PERFORM @REFUSE@(
            NEW.adjudicated_by_id IS DISTINCT FROM app_actor_id()
            OR scholarships_has_case_conflict(NEW.application_id, NEW.adjudicated_by_id)
            OR scholarships_took_part(NEW.application_id, NEW.adjudicated_by_id),
            'someone with no earlier part in the case answers a request');
    END IF;
"""

# (table, function, events, variables, body)
GUARDS = [
    (CYCLE, "scholarships_guard_cycle_lifecycle", "INSERT OR UPDATE", "rubric record;", GUARD_CYCLE_LIFECYCLE),
    (
        RUBRIC,
        "scholarships_guard_rubric_version",
        "INSERT OR UPDATE",
        "cycle record; request record;",
        GUARD_RUBRIC,
    ),
    (AMENDMENT, "scholarships_guard_rubric_amendment", "INSERT OR UPDATE", "cycle record;", GUARD_AMENDMENT),
    (ATTESTATION, "scholarships_guard_attestation", "INSERT", "", GUARD_ATTESTATION),
    (SNAPSHOT, "scholarships_guard_snapshot", "INSERT", "app record; rubric record;", GUARD_SNAPSHOT),
    (EVALUATION, "scholarships_guard_evaluation", "INSERT", "snapshot record; earlier record;", GUARD_EVALUATION),
    (CONTEST, "scholarships_guard_contest", "INSERT OR UPDATE", "", GUARD_CONTEST),
    (ASSIGNMENT, "scholarships_guard_blind_review", "INSERT OR UPDATE", "", GUARD_BLIND_REVIEW),
    (DECISION, "scholarships_guard_open_request", "INSERT", "", GUARD_OPEN_REQUEST),
]

_CHANGES = ("SELECT", "INSERT", "UPDATE")
_STAYS = ("SELECT", "INSERT")
TABLES = [
    secure_table(RUBRIC, [Policy("staff_read", "SELECT", holds_org_wide(STAFF_READERS))], system=_CHANGES),
    # The expected effect of an amendment tells about every application, so a conflict with one closes it whole.
    secure_table(
        AMENDMENT,
        [
            Policy(
                "staff_read",
                "SELECT",
                f"{holds_org_wide(STAFF_READERS)} AND NOT (SELECT {OWN_CYCLE_CONFLICT.replace('uuid', 'cycle_id')})",
            )
        ],
        system=_CHANGES,
    ),
    secure_table(
        ATTESTATION,
        [
            Policy(
                "staff_read",
                "SELECT",
                f"{holds_org_wide(MANAGERS)} AND NOT (SELECT {OWN_PERSON_CONFLICT.replace('uuid', 'beneficiary_id')})",
            )
        ],
        system=_STAYS,
    ),
    secure_table(SNAPSHOT, [], system=_STAYS),
    secure_table(
        EVALUATION,
        [Policy("score_read", "SELECT", f"(SELECT {CAN_READ.replace('uuid', 'application_id')})")],
        system=_STAYS,
    ),
    secure_table(
        CONTEST,
        [
            Policy(
                "staff_read",
                "SELECT",
                f"{holds_org_wide(SCORE_READERS)} "
                "AND application_id <> ALL ((SELECT app_recused_scholarship_ids())::uuid[]) "
                f"AND NOT (SELECT {OWN_PART.replace('uuid', 'application_id')})",
            )
        ],
        system=_CHANGES,
    ),
]


def _guards() -> tuple[list[str], list[str]]:
    # A guard that returns early must still hand the caller's setting back.
    done = "PERFORM set_config('app.is_system', caller_system, true); RETURN NEW;"
    forward = [
        refuse_if_sql(REFUSE),
        *(
            statement
            for _, name, _, variables, body in GUARDS
            for statement in guard_sql(name, variables, _filled_in(body.replace("RETURN NEW;", done)))
        ),
        *(
            f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
            for table, name, events, _, _ in GUARDS
        ),
    ]
    reverse = [
        *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, *_ in GUARDS),
        *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, *_ in GUARDS),
        f"DROP FUNCTION IF EXISTS {REFUSE}(boolean, text)",
    ]
    return forward, reverse


def _lookups() -> tuple[list[str], list[str]]:
    forward = [
        *(_filled_in(statement) for _, statement in LOOKUPS),
        *(
            f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC"
            for signature, _ in LOOKUPS
            if signature not in (CAN_READ, OWN_CYCLE_CONFLICT, OWN_PART, OWN_PERSON_CONFLICT)
        ),
        *restrict_function_sql(CAN_READ, EVALUATION),
        *restrict_function_sql(OWN_CYCLE_CONFLICT, AMENDMENT),
        *restrict_function_sql(OWN_PART, CONTEST),
        *restrict_function_sql(OWN_PERSON_CONFLICT, ATTESTATION),
    ]
    return forward, [f"DROP FUNCTION IF EXISTS {signature}" for signature, _ in reversed(LOOKUPS)]


STEPS = [
    *(
        owner_reads_sql(table)
        for table in (
            CYCLE,
            APPLICATION,
            REVISION,
            CHECKLIST,
            ASSIGNMENT,
            REVIEW,
            CONFLICT,
            DECISION,
            ATTESTATION,
        )
    ),
    _lookups(),
    _guards(),
    *(append_only_sql(table) for table in APPEND_ONLY),
    *TABLES,
]
FORWARD_SQL = [statement for forward, _ in STEPS for statement in forward]
REVERSE_SQL = [statement for _, reverse in reversed(STEPS) for statement in reverse]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: Sequence[str]) -> None:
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
        ("scholarships", "0003_rubrics_and_evaluations"),
        ("beneficiaries", "0004_owner_read"),
        ("identity", "0018_grant_delegation_guard"),
        ("platform", "0005_generic_append_only_guard"),
        ("surveys", "0002_survey_rules"),
        ("workspaces", "0002_committee_rules"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
