"""Who may read what is kept about donors, and what these rows must satisfy whichever code writes them.

A donor's own people read the programmes they fund, published figures and the cards of adults who agreed, each only
for their own donor. No rule about beneficiaries, schooling, scholarships, teams or surveys names their role.

A sponsorship card stands on one consent. The database works out by itself, every time a card is read or written,
whether that consent is still the newest answer of someone who is an adult.

A database that has been migrated already ran these statements, so changing them takes a migration of its own.
"""

from __future__ import annotations

from apps.beneficiaries.db.row_access import staff_over
from apps.platform.db.append_only import NO_TRUNCATE_SUFFIX, append_only_sql
from apps.platform.db.guards import guard_sql, refuse_if_sql
from apps.platform.db.row_policies import (
    IS_ACTOR,
    Policy,
    fixed_columns,
    holds_any,
    holds_org_wide,
    owner_reads_sql,
    restrict_function_sql,
    role_array,
    secure_table,
    through,
)

PARTNER = "donors_donorpartner"
POLICY = "donors_namedsponsorshippolicy"
PROGRAMME = "donors_donorfundedprogrammelink"
MILESTONE = "donors_donorprogrammemilestone"
SNAPSHOT = "donors_donorimpactsnapshot"
COHORT = "donors_donorsnapshotcohort"
CARD = "donors_approvedsponsorshipcard"
CONSENT = "beneficiaries_beneficiarysponsorshipconsent"
BENEFICIARY = "beneficiaries_beneficiary"
TABLES = (PARTNER, POLICY, PROGRAMME, MILESTONE, SNAPSHOT, COHORT, CARD, CONSENT)

# Fixed copies of the policy's role sets, so an applied migration never changes meaning; tests compare them.
STAFF = ("System Admin", "Leadership coordinator", "Records steward")
CUSTODIANS = ("Safeguarding focal point",)
DONOR = ("Donor partner",)
# Every role through which an account can be linked to the record of the person it belongs to.
OWNERS = ("Graduate", "Selected graduate facilitator")

LIVE_CONSENT_SIGNATURE = "app_live_sponsorship_consent(uuid, uuid)"
# Null unless everything still holds. Of two answers given at one moment, the refusal counts.
LIVE_CONSENT = f"""
CREATE FUNCTION app_live_sponsorship_consent(target_beneficiary_id uuid, target_donor_id uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT latest.id
    FROM public.donors_donorpartner d
    JOIN public.donors_namedsponsorshippolicy p ON p.id = d.sponsorship_policy_id
    CROSS JOIN LATERAL (
        SELECT c.id, c.policy_id, c.user_id, c.consent_action, c.cross_border_acknowledged, c.expires_at
        FROM public.beneficiaries_beneficiarysponsorshipconsent c
        WHERE c.beneficiary_id = target_beneficiary_id AND c.donor_partner_id = d.id
        ORDER BY c.created_at DESC, (c.consent_action = 'REVOKED') DESC
        LIMIT 1) latest
    WHERE d.id = target_donor_id
      AND d.allow_named_sponsorship AND d.archived_at IS NULL
      AND p.approved_at IS NOT NULL AND p.revoked_at IS NULL AND p.adult_only
      AND latest.policy_id = p.id AND latest.consent_action = 'GRANTED'
      AND latest.cross_border_acknowledged AND latest.expires_at > statement_timestamp()
      -- An answer counts only while whoever gave it can open their own record and take it back.
      AND EXISTS (
          SELECT 1 FROM public.beneficiaries_beneficiary b
          JOIN public.identity_appuser u ON u.id = b.user_id
          JOIN public.identity_rolegrant g ON g.user_id = u.id
          WHERE b.id = target_beneficiary_id AND b.user_id = latest.user_id AND b.archived_at IS NULL
            AND u.is_active AND u.deactivated_at IS NULL AND NOT u.recovery_pending
            AND g.role = ANY ({role_array(OWNERS)}) AND g.revoked_at IS NULL
            AND g.valid_from <= statement_timestamp()
            AND (g.valid_until IS NULL OR g.valid_until > statement_timestamp()))
      AND NOT public.app_beneficiary_is_minor(target_beneficiary_id)
$$
"""  # noqa: S608

_OWN_DONOR = f"ANY ((SELECT app_granted_scope_ids('DONOR_PARTNER', {role_array(DONOR)}))::uuid[])"

SECURED = [
    secure_table(table, policies)
    for table, policies in {
        # The donor's own people get their name from the server. The row also holds what staff wrote about them.
        PARTNER: [Policy("staff_read", "SELECT", holds_org_wide(STAFF))],
        POLICY: [Policy("staff_read", "SELECT", holds_org_wide((*STAFF, *CUSTODIANS)))],
        PROGRAMME: [
            Policy("staff_read", "SELECT", holds_org_wide(STAFF)),
            Policy("donor_read", "SELECT", f"donor_partner_id = {_OWN_DONOR}"),
        ],
        MILESTONE: [
            Policy("staff_read", "SELECT", holds_org_wide(STAFF)),
            Policy(
                "donor_read",
                "SELECT",
                through(PROGRAMME, "funded_programme_id", f"parent.donor_partner_id = {_OWN_DONOR}"),
            ),
        ],
        SNAPSHOT: [
            Policy("staff_read", "SELECT", holds_org_wide(STAFF)),
            Policy("donor_read", "SELECT", f"status = 'published' AND donor_partner_id = {_OWN_DONOR}"),
        ],
        COHORT: [],
        CARD: [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", STAFF)),
            Policy(
                "donor_read",
                "SELECT",
                f"published_at IS NOT NULL AND revoked_at IS NULL AND donor_partner_id = {_OWN_DONOR} "
                "AND consent_id = app_live_sponsorship_consent(beneficiary_id, donor_partner_id)",
            ),
        ],
        CONSENT: [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", STAFF)),
            Policy(
                "own_read",
                "SELECT",
                f"user_id = {IS_ACTOR} AND {holds_any(OWNERS)} "
                f"AND {through(BENEFICIARY, 'beneficiary_id', f'parent.user_id = {IS_ACTOR}')}",
            ),
        ],
    }.items()
]
OWNER_READS = [owner_reads_sql(table) for table in TABLES]
APPEND_ONLY = [append_only_sql(COHORT), append_only_sql(CONSENT)]
FIXED = [
    fixed_columns(table, columns, name="fixed", even_for_the_system=True)
    for table, columns in {
        PARTNER: ("id", "scope_kind", "partner_code", "created_by_id", "created_at"),
        POLICY: (
            "code",
            "label",
            "dpia_reference_code",
            "legal_basis_summary",
            "allowed_share_fields_json",
            "adult_only",
            "proposed_by_id",
            "created_at",
        ),
        PROGRAMME: (
            "donor_partner_id",
            "programme_kind",
            "programme_id",
            "programme_public_title",
            "currency",
            "committed_minor",
            "active_from",
            "created_by_id",
            "created_at",
        ),
        MILESTONE: ("funded_programme_id", "title", "summary", "due_on", "created_by_id", "created_at"),
        SNAPSHOT: (
            "donor_partner_id",
            "funded_programme_id",
            "title",
            "coverage",
            "definition_version",
            "figures",
            "prepared_by_id",
            "prepared_at",
        ),
        CARD: ("donor_partner_id", "beneficiary_id", "consent_id", "prepared_by_id", "created_at"),
    }.items()
]
KEYS = {
    "donors_partner_scope_registered": (PARTNER, "(id, scope_kind) REFERENCES identity_scopenode (id, kind)"),
    "donors_snapshot_counts_own_programme": (
        SNAPSHOT,
        f"(funded_programme_id, donor_partner_id) REFERENCES {PROGRAMME} (id, donor_partner_id)",
    ),
}

GUARD_PARTNER = """
    PERFORM donors_refuse_if(
        NEW.allow_named_sponsorship AND (TG_OP = 'INSERT' OR NOT OLD.allow_named_sponsorship
            OR NEW.sponsorship_policy_id IS DISTINCT FROM OLD.sponsorship_policy_id)
        AND NOT EXISTS (
            SELECT 1 FROM donors_namedsponsorshippolicy p
            WHERE p.id = NEW.sponsorship_policy_id AND p.approved_at IS NOT NULL AND p.revoked_at IS NULL),
        'named sponsorship needs a policy two custodians approved');
"""
GUARD_POLICY = """
    IF TG_OP = 'INSERT' THEN
        PERFORM donors_refuse_if(
            NEW.approved_at IS NOT NULL OR NEW.revoked_at IS NOT NULL, 'a sponsorship policy starts as a proposal');
        PERFORM donors_refuse_if(
            jsonb_typeof(NEW.allowed_share_fields_json) <> 'array'
            OR jsonb_array_length(NEW.allowed_share_fields_json) = 0
            OR NOT NEW.allowed_share_fields_json <@ '["first_name", "programme_stage", "narrative"]'::jsonb,
            'a sponsorship policy names what may be shared');
    ELSE
        PERFORM donors_refuse_if(
            OLD.approved_at IS NOT NULL AND ROW(NEW.approved_at, NEW.approved_by_id)
                IS DISTINCT FROM ROW(OLD.approved_at, OLD.approved_by_id),
            'an approved policy stays approved until it is ended');
        PERFORM donors_refuse_if(
            OLD.revoked_at IS NOT NULL AND ROW(NEW.revoked_at, NEW.revoked_by_id, NEW.approved_at)
                IS DISTINCT FROM ROW(OLD.revoked_at, OLD.revoked_by_id, OLD.approved_at),
            'an ended policy stays ended');
    END IF;
"""
GUARD_CONSENT = """
    IF NEW.consent_action = 'GRANTED' THEN
        PERFORM donors_refuse_if(
            app_beneficiary_is_minor(NEW.beneficiary_id), 'only an adult agrees to named sponsorship');
        SELECT p.allowed_share_fields_json AS fields INTO agreed
        FROM donors_donorpartner d JOIN donors_namedsponsorshippolicy p ON p.id = d.sponsorship_policy_id
        WHERE d.id = NEW.donor_partner_id AND d.allow_named_sponsorship AND d.archived_at IS NULL
          AND p.id = NEW.policy_id AND p.approved_at IS NOT NULL AND p.revoked_at IS NULL;
        PERFORM donors_refuse_if(
            agreed.fields IS NULL OR jsonb_typeof(NEW.granted_scopes_json) <> 'array'
            OR jsonb_array_length(NEW.granted_scopes_json) = 0
            OR NOT NEW.granted_scopes_json <@ agreed.fields,
            'a sponsor learns only what the policy in force allows');
    END IF;
"""
# Ending a card and erasing its words must work whatever became of the consent. Anything else needs all of it.
GUARD_CARD = """
    IF TG_OP = 'UPDATE' THEN
        PERFORM donors_refuse_if(
            OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at,
            'a withdrawn card stays withdrawn');
        PERFORM donors_refuse_if(
            (OLD.published_at IS NOT NULL OR NEW.revoked_at IS NOT NULL)
            AND ROW(NEW.published_at, NEW.approved_by_id) IS DISTINCT FROM ROW(OLD.published_at, OLD.approved_by_id),
            'a card is approved once');
        PERFORM donors_refuse_if(
            NEW.revoked_at IS NULL AND ROW(NEW.display_first_name, NEW.programme_stage_label, NEW.approved_narrative)
                IS DISTINCT FROM ROW(OLD.display_first_name, OLD.programme_stage_label, OLD.approved_narrative),
            'the words of a card never change');
    END IF;
    IF TG_OP = 'INSERT' OR NEW.revoked_at IS NULL THEN
        PERFORM donors_refuse_if(
            app_beneficiary_is_minor(NEW.beneficiary_id), 'only an adult is ever named to a sponsor');
        PERFORM donors_refuse_if(
            NOT EXISTS (
                SELECT 1 FROM donors_donorpartner d
                JOIN donors_namedsponsorshippolicy p ON p.id = d.sponsorship_policy_id
                WHERE d.id = NEW.donor_partner_id AND d.allow_named_sponsorship AND p.revoked_at IS NULL),
            'this donor has no named sponsorship');
        PERFORM donors_refuse_if(
            NEW.consent_id IS DISTINCT FROM app_live_sponsorship_consent(NEW.beneficiary_id, NEW.donor_partner_id),
            'a card needs the consent in force');
        SELECT c.granted_scopes_json AS fields INTO agreed
        FROM beneficiaries_beneficiarysponsorshipconsent c WHERE c.id = NEW.consent_id;
        PERFORM donors_refuse_if(
            (NEW.display_first_name <> '' AND NOT agreed.fields ? 'first_name')
            OR (NEW.programme_stage_label <> '' AND NOT agreed.fields ? 'programme_stage')
            OR (NEW.approved_narrative <> '' AND NOT agreed.fields ? 'narrative'),
            'a card shows only what the person agreed to');
        PERFORM donors_refuse_if(
            TG_OP = 'INSERT' AND NEW.published_at IS NOT NULL, 'a card waits for a second person');
    END IF;
"""
# (table, trigger and function, events, variables, body)
GUARDS = [
    (PARTNER, "donors_guard_partner", "INSERT OR UPDATE", "", GUARD_PARTNER),
    (POLICY, "donors_guard_sponsorship_policy", "INSERT OR UPDATE", "", GUARD_POLICY),
    (CONSENT, "donors_guard_sponsorship_consent", "INSERT", "agreed record;", GUARD_CONSENT),
    (CARD, "donors_guard_sponsorship_card", "INSERT OR UPDATE", "agreed record;", GUARD_CARD),
]
# Later figures are compared with every snapshot, and the rest proves what was agreed and shown.
KEPT = (PARTNER, POLICY, PROGRAMME, MILESTONE, SNAPSHOT, CARD)

FORWARD_SQL = [
    refuse_if_sql("donors_refuse_if"),
    *(statement for forward, _ in OWNER_READS for statement in forward),
    LIVE_CONSENT,
    *restrict_function_sql(LIVE_CONSENT_SIGNATURE, CARD),
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY {key} ON DELETE RESTRICT"
        for name, (table, key) in KEYS.items()
    ),
    *(statement for _, name, _, variables, body in GUARDS for statement in guard_sql(name, variables, body)),
    *(
        f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    f"CREATE TRIGGER {SNAPSHOT}_finished BEFORE UPDATE ON {SNAPSHOT} FOR EACH ROW "
    "WHEN (OLD.status IN ('published', 'discarded')) EXECUTE FUNCTION app_refuse_change()",
    *(
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION app_refuse_change()"
        for table in KEPT
    ),
    f"CREATE TRIGGER {SNAPSHOT}{NO_TRUNCATE_SUFFIX} BEFORE TRUNCATE ON {SNAPSHOT} "
    "FOR EACH STATEMENT EXECUTE FUNCTION app_refuse_change()",
    *(statement for forward, _ in (*FIXED, *APPEND_ONLY, *SECURED) for statement in forward),
]
REVERSE_SQL = [
    *(statement for _, reverse in (*SECURED, *APPEND_ONLY, *FIXED) for statement in reverse),
    f"DROP TRIGGER IF EXISTS {SNAPSHOT}{NO_TRUNCATE_SUFFIX} ON {SNAPSHOT}",
    *(f"DROP TRIGGER IF EXISTS {table}_no_delete ON {table}" for table in KEPT),
    f"DROP TRIGGER IF EXISTS {SNAPSHOT}_finished ON {SNAPSHOT}",
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, _, _, _ in GUARDS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, _, _, _ in GUARDS),
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for name, (table, _) in KEYS.items()),
    f"DROP FUNCTION IF EXISTS {LIVE_CONSENT_SIGNATURE}",
    *(statement for _, reverse in OWNER_READS for statement in reverse),
    "DROP FUNCTION IF EXISTS donors_refuse_if(boolean, text)",
]
