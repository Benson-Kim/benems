from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from apps.identity.domain.policy import (
    RULES,
    Action,
    Actor,
    AuthorizationContext,
    GrantFacts,
    ScopeRef,
    assert_allowed,
    evaluate_policy,
)
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier, clearance_to_assign
from apps.platform.domain.errors import PermissionDeniedError

pytestmark = pytest.mark.security_authz

NOW = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
ORG = ScopeRef(ScopeType.ORGANIZATION)
EVENT_A = ScopeRef(ScopeType.EVENT, uuid.UUID(int=1))
EVENT_B = ScopeRef(ScopeType.EVENT, uuid.UUID(int=2))
DAY_IN_A = ScopeRef(ScopeType.RETREAT_DAY, uuid.UUID(int=11))
SCHOOL = ScopeRef(ScopeType.SCHOOL, ref="Alliance High")


def actor(*grants: GrantFacts, member_id: str = "m-1") -> Actor:
    return Actor(actor_id=uuid.UUID(int=99), member_id=member_id, grants=grants)


def g(role: Role, scope: ScopeRef = ORG, **extra: Any) -> GrantFacts:
    return GrantFacts(role=role, scope=scope, **extra)


def ctx(**extra: Any) -> AuthorizationContext:
    return AuthorizationContext(now=NOW, **extra)


def test_role_in_the_rule_is_allowed_with_a_versioned_policy_id() -> None:
    decision = evaluate_policy(actor(g(Role.RECORDS_STEWARD)), Action.BENEFICIARY_EDIT, ctx())
    assert decision.allowed
    assert decision.policy_id == "pol.beneficiary.edit.v2"
    assert decision.grant is not None
    assert decision.grant.role == Role.RECORDS_STEWARD


def test_role_outside_the_rule_is_denied() -> None:
    decision = evaluate_policy(actor(g(Role.CONTENT_EDITOR)), Action.BENEFICIARY_EDIT, ctx())
    assert not decision.allowed
    assert decision.policy_id == "pol.beneficiary.edit.v2:role-denied"


def test_no_grants_is_denied() -> None:
    assert not evaluate_policy(actor(), Action.EXPORT_REQUEST, ctx()).allowed


@pytest.mark.parametrize(
    "window",
    [
        {"valid_until": NOW - timedelta(seconds=1)},
        {"valid_until": NOW},
        {"valid_from": NOW + timedelta(minutes=1)},
        {"revoked": True},
    ],
)
def test_grant_outside_its_window_or_revoked_is_denied(window: dict[str, Any]) -> None:
    decision = evaluate_policy(actor(g(Role.RECORDS_STEWARD, **window)), Action.BENEFICIARY_EDIT, ctx())
    assert not decision.allowed
    assert decision.policy_id.endswith(":grant-expired")


def test_grant_inside_its_window_is_allowed() -> None:
    live = g(Role.RECORDS_STEWARD, valid_from=NOW - timedelta(days=1), valid_until=NOW + timedelta(days=1))
    assert evaluate_policy(actor(live), Action.BENEFICIARY_EDIT, ctx()).allowed


def test_event_scope_matches_only_its_event() -> None:
    who = actor(g(Role.EVENT_COORDINATOR, EVENT_A))
    assert evaluate_policy(who, Action.EVENT_EDIT, ctx(required_scope=EVENT_A)).allowed
    other = evaluate_policy(who, Action.EVENT_EDIT, ctx(required_scope=EVENT_B))
    assert other.policy_id.endswith(":out-of-scope")
    assert other.refusal == "Your access does not cover this record. If you need it, ask an access administrator."


def test_scoped_grant_cannot_act_organization_wide() -> None:
    who = actor(g(Role.EVENT_COORDINATOR, EVENT_A))
    assert evaluate_policy(who, Action.EVENT_EDIT, ctx()).policy_id.endswith(":out-of-scope")


def test_include_descendants_reaches_child_activities_of_an_event() -> None:
    narrow = actor(g(Role.RETREAT_COORDINATOR, EVENT_A))
    wide = actor(g(Role.RETREAT_COORDINATOR, EVENT_A, include_descendants=True))
    context = ctx(required_scope=DAY_IN_A, scope_ancestors=(EVENT_A,))
    assert not evaluate_policy(narrow, Action.EVENT_EDIT, context).allowed
    assert evaluate_policy(wide, Action.EVENT_EDIT, context).allowed
    unrelated = ctx(required_scope=DAY_IN_A, scope_ancestors=(EVENT_B,))
    assert not evaluate_policy(wide, Action.EVENT_EDIT, unrelated).allowed


def test_include_descendants_on_a_non_event_scope_is_ignored() -> None:
    who = actor(g(Role.SCHOOL_LIAISON, SCHOOL, include_descendants=True))
    child = ScopeRef(ScopeType.RETREAT_SESSION, uuid.UUID(int=5))
    assert not evaluate_policy(
        who, Action.EDUCATION_RECORD, ctx(required_scope=child, scope_ancestors=(SCHOOL,))
    ).allowed


def test_school_scope_matches_by_reference_and_blank_references_never_match() -> None:
    who = actor(g(Role.SCHOOL_LIAISON, SCHOOL))
    assert evaluate_policy(who, Action.EDUCATION_RECORD, ctx(required_scope=SCHOOL)).allowed
    blank = actor(g(Role.SCHOOL_LIAISON, ScopeRef(ScopeType.SCHOOL, ref="  ")))
    assert not evaluate_policy(
        blank, Action.EDUCATION_RECORD, ctx(required_scope=ScopeRef(ScopeType.SCHOOL, ref=""))
    ).allowed


@pytest.mark.parametrize("scope_kind", [ScopeType.RETREAT_DAY, ScopeType.RETREAT_SESSION])
def test_retreat_scopes_match_by_id(scope_kind: ScopeType) -> None:
    target = ScopeRef(scope_kind, uuid.UUID(int=7))
    who = actor(g(Role.RETREAT_COORDINATOR, target))
    assert evaluate_policy(who, Action.EVENT_EDIT, ctx(required_scope=target)).allowed
    assert not evaluate_policy(
        who, Action.EVENT_EDIT, ctx(required_scope=replace(target, scope_id=uuid.UUID(int=8)))
    ).allowed


def test_organization_grant_covers_every_scope() -> None:
    who = actor(g(Role.EVENT_COORDINATOR))
    assert evaluate_policy(who, Action.EVENT_EDIT, ctx(required_scope=EVENT_B)).allowed


def _allow_role(monkeypatch: pytest.MonkeyPatch, action: Action, role: Role) -> None:
    """Make ``role`` eligible for ``action`` so the scope and ownership rules are what decide."""
    monkeypatch.setitem(RULES, action, replace(RULES[action], roles=frozenset({role})))


@pytest.mark.parametrize("role", [Role.GRADUATE, Role.SCHOOL_REPRESENTATIVE])
def test_external_roles_never_act_at_organization_scope(monkeypatch: pytest.MonkeyPatch, role: Role) -> None:
    _allow_role(monkeypatch, Action.EDUCATION_RECORD, role)
    org_grant = evaluate_policy(actor(g(role)), Action.EDUCATION_RECORD, ctx())
    assert org_grant.policy_id.endswith(":out-of-scope")
    on_target = evaluate_policy(actor(g(role)), Action.EDUCATION_RECORD, ctx(required_scope=SCHOOL))
    assert not on_target.allowed
    scoped = evaluate_policy(actor(g(role, SCHOOL)), Action.EDUCATION_RECORD, ctx(required_scope=SCHOOL))
    assert scoped.allowed


def test_separation_of_duties_blocks_the_author() -> None:
    who = actor(g(Role.SCHOLARSHIP_APPROVER))
    decision = evaluate_policy(who, Action.SCHOLARSHIP_DECIDE, ctx(disallow_actor_ids=frozenset({"m-1"})))
    assert decision.policy_id == "pol.scholarship.decide.v2:separation-of-duties"
    by_id = evaluate_policy(who, Action.SCHOLARSHIP_DECIDE, ctx(disallow_actor_ids=frozenset({str(uuid.UUID(int=99))})))
    assert not by_id.allowed


def test_conflict_of_interest_recuses_the_actor() -> None:
    who = actor(g(Role.SCHOLARSHIP_REVIEWER))
    decision = evaluate_policy(who, Action.SCHOLARSHIP_RECOMMEND, ctx(conflicted_member_ids=frozenset({"m-1"})))
    assert decision.policy_id.endswith(":conflict-recusal")


def test_system_admin_is_not_exempt_from_conflict_or_separation_of_duties() -> None:
    who = actor(g(Role.SYSTEM_ADMIN))
    assert not evaluate_policy(who, Action.SCHOLARSHIP_DECIDE, ctx(conflicted_member_ids=frozenset({"m-1"}))).allowed
    assert not evaluate_policy(who, Action.SCHOLARSHIP_DECIDE, ctx(disallow_actor_ids=frozenset({"m-1"}))).allowed


def test_safeguarding_requires_an_explicit_grant() -> None:
    context = ctx(sensitivity=SensitivityTier.SAFEGUARDING)
    plain = evaluate_policy(actor(g(Role.MENTOR_SURVEY_COORDINATOR)), Action.BENEFICIARY_NOTE, context)
    assert plain.policy_id.endswith(":safeguarding-denied")
    flagged = actor(g(Role.MENTOR_SURVEY_COORDINATOR, has_safeguarding_grant=True))
    assert evaluate_policy(flagged, Action.BENEFICIARY_NOTE, context).allowed


def test_safeguarding_focal_point_role_carries_safeguarding_access() -> None:
    context = ctx(sensitivity=SensitivityTier.SAFEGUARDING)
    assert evaluate_policy(actor(g(Role.SAFEGUARDING_FOCAL_POINT)), Action.BENEFICIARY_SUPPORT_CASE, context).allowed


def test_system_admin_without_a_safeguarding_grant_is_denied() -> None:
    context = ctx(sensitivity=SensitivityTier.SAFEGUARDING)
    decision = evaluate_policy(
        actor(g(Role.SYSTEM_ADMIN, sensitivity_tier=SensitivityTier.RESTRICTED)), Action.BENEFICIARY_NOTE, context
    )
    assert not decision.allowed
    assert decision.policy_id.endswith(":safeguarding-denied")
    with pytest.raises(PermissionDeniedError) as raised:
        assert_allowed(actor(g(Role.SYSTEM_ADMIN)), Action.BENEFICIARY_NOTE, context)
    assert raised.value.details["policy_id"] == "pol.beneficiary.note.v2:safeguarding-denied"


def test_restricted_records_need_a_restricted_tier() -> None:
    context = ctx(sensitivity=SensitivityTier.RESTRICTED)
    assert not evaluate_policy(actor(g(Role.RECORDS_STEWARD)), Action.BENEFICIARY_EDIT, context).allowed
    restricted = actor(g(Role.RECORDS_STEWARD, sensitivity_tier=SensitivityTier.RESTRICTED))
    assert evaluate_policy(restricted, Action.BENEFICIARY_EDIT, context).allowed


def test_owner_check_allows_self_service_and_refuses_others(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_role(monkeypatch, Action.EDUCATION_RECORD, Role.GRADUATE)
    graduate = actor(g(Role.GRADUATE, SCHOOL), member_id="grad-7")
    own = ctx(required_scope=SCHOOL, owner_member_id="grad-7")
    assert evaluate_policy(graduate, Action.EDUCATION_RECORD, own).allowed
    other = evaluate_policy(graduate, Action.EDUCATION_RECORD, ctx(required_scope=SCHOOL, owner_member_id="grad-8"))
    assert other.policy_id.endswith(":owner-mismatch")
    blank = evaluate_policy(graduate, Action.EDUCATION_RECORD, ctx(required_scope=SCHOOL, owner_member_id=" "))
    assert not blank.allowed


def test_organization_staff_pass_the_owner_check() -> None:
    staff = actor(g(Role.RECORDS_STEWARD), member_id="staff-1")
    assert evaluate_policy(staff, Action.BENEFICIARY_EDIT, ctx(owner_member_id="grad-8")).allowed


def test_unknown_action_is_denied() -> None:
    decision = evaluate_policy(actor(g(Role.SYSTEM_ADMIN)), "nope.action", ctx())  # type: ignore[arg-type]
    assert decision.policy_id == "pol.deny.unknown-action"


def test_privileged_grant_action_is_system_admin_only() -> None:
    assert evaluate_policy(actor(g(Role.SYSTEM_ADMIN)), Action.ACCESS_GRANT_PRIVILEGED, ctx()).allowed
    assert not evaluate_policy(actor(g(Role.ACCESS_ADMINISTRATOR)), Action.ACCESS_GRANT_PRIVILEGED, ctx()).allowed


SERVER_ONLY = ("access.", "user.", "mfaRecovery.", "import.", "erasure.", "legalHold.", "account.")
# Areas where every rule is still the first.
FIRST_VERSION_AREAS = (
    "safeguarding.",
    "workspace.",
    "collaboration.",
    "coordination.",
    "majority.",
    "donor.",
    "sponsorship.",
    "chat.",
    "call.",
)
FIRST_VERSION_ACTIONS = {
    Action.PORTAL_SPONSORSHIP_CONSENT,
    Action.PORTAL_ADULT_CONSENT,
    Action.ALLOCATION_EDIT,
    Action.ALLOCATION_DISBURSE,
    Action.FINANCE_VIEW,
    Action.FINANCE_POOL_VIEW,
    Action.FINANCE_POOL_MANAGE,
    Action.FINANCE_POOL_WITHDRAW_REQUEST,
    Action.FINANCE_POOL_WITHDRAW_APPROVE,
    Action.FINANCE_LEDGER_VIEW,
    Action.FINANCE_LEDGER_KEEP,
    Action.FINANCE_LEDGER_APPROVE,
    Action.SCHOOL_VIEW,
    Action.SCHOOL_MANAGE,
    Action.BENEFICIARY_VIEW,
    Action.BENEFICIARY_VIEW_FAMILY,
    Action.BENEFICIARY_LINK_ACCOUNT,
    Action.BENEFICIARY_DECIDE_MERGE,
    Action.EDUCATION_VIEW,
    Action.SURVEY_VIEW,
    Action.SURVEY_MANAGE,
    Action.SURVEY_EVIDENCE,
    Action.TRANSCRIPT_VIEW,
    Action.TRANSCRIPT_REVIEW,
    Action.THREAD_VIEW,
    Action.PORTAL_SURVEY_SUBMIT,
    Action.PORTAL_TRANSCRIPT_UPLOAD,
    Action.PORTAL_MESSAGE_MANAGE,
    Action.SCHOLARSHIP_VIEW,
    Action.PORTAL_SCHOLARSHIP_WRITE,
    Action.TEAM_VIEW,
    Action.TEAM_DELETE,
    Action.EVENT_VIEW,
    Action.MISSION_RECORD_ATTENDANCE,
    Action.MISSION_APPROVE_PLAN,
    Action.MISSION_APPROVE_SAFEGUARDING,
    Action.MISSION_EXPORT_PACK,
    Action.MISSION_END,
}


def test_every_ui_action_has_a_rule() -> None:
    ui_actions = {action for action in Action if "." in action.value and not action.value.startswith(SERVER_ONLY)}
    assert ui_actions <= set(RULES)
    for action in ui_actions:
        first = action in FIRST_VERSION_ACTIONS or action.value.startswith(FIRST_VERSION_AREAS)
        version = "v1" if first else "v2"
        assert RULES[action].policy_id == f"pol.{action.value}.{version}"


@pytest.mark.parametrize(
    ("role", "tier", "safeguarding", "needed"),
    [
        (Role.RECORDS_STEWARD, SensitivityTier.STANDARD, False, SensitivityTier.STANDARD),
        (Role.RECORDS_STEWARD, SensitivityTier.RESTRICTED, False, SensitivityTier.RESTRICTED),
        (Role.RECORDS_STEWARD, SensitivityTier.STANDARD, True, SensitivityTier.SAFEGUARDING),
        (Role.SAFEGUARDING_FOCAL_POINT, SensitivityTier.STANDARD, False, SensitivityTier.SAFEGUARDING),
    ],
)
def test_assigning_access_needs_the_clearance_it_gives(
    role: Role, tier: SensitivityTier, safeguarding: bool, needed: SensitivityTier
) -> None:
    assert clearance_to_assign(role, tier, safeguarding) == needed


@pytest.mark.parametrize(
    ("held", "target"),
    [
        (ScopeRef(ScopeType.EVENT, ref="Retreat 2026"), ScopeRef(ScopeType.EVENT, uuid.UUID(int=7), "Retreat 2026")),
        (ScopeRef(ScopeType.EVENT, uuid.UUID(int=7), "Retreat"), ScopeRef(ScopeType.EVENT, ref="Retreat")),
    ],
)
def test_a_matching_label_never_stands_in_for_a_scope_id(held: ScopeRef, target: ScopeRef) -> None:
    decision = evaluate_policy(actor(g(Role.EVENT_COORDINATOR, held)), Action.EVENT_EDIT, ctx(required_scope=target))
    assert not decision.allowed
    assert decision.policy_id.endswith(":out-of-scope")


def test_labels_match_only_when_neither_side_has_an_id() -> None:
    held = ScopeRef(ScopeType.EVENT, ref="Retreat 2026")
    context = ctx(required_scope=ScopeRef(ScopeType.EVENT, ref="Retreat 2026"))
    assert evaluate_policy(actor(g(Role.EVENT_COORDINATOR, held)), Action.EVENT_EDIT, context).allowed


def test_child_activity_coverage_is_handed_out_only_by_someone_who_holds_it() -> None:
    narrow = g(Role.ACCESS_ADMINISTRATOR, EVENT_A)
    wide = g(Role.ACCESS_ADMINISTRATOR, EVENT_A, include_descendants=True)
    context = ctx(required_scope=EVENT_A, delegates_descendants=True)
    refused = evaluate_policy(actor(narrow), Action.ACCESS_GRANT, context)
    assert not refused.allowed
    assert refused.policy_id.endswith(":out-of-scope")
    assert evaluate_policy(actor(wide), Action.ACCESS_GRANT, context).allowed
    assert evaluate_policy(actor(narrow, wide), Action.ACCESS_GRANT, context).grant == wide
    assert evaluate_policy(actor(g(Role.ACCESS_ADMINISTRATOR)), Action.ACCESS_GRANT, context).allowed
