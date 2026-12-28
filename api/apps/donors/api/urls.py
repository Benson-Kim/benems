from __future__ import annotations

from apps.donors.api.views import partners, portal, snapshots, sponsorship
from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route

_ONE = "donors/{donor_id}"
_PROGRAMME = f"{_ONE}/funded-programmes/{{programme_id}}"
_SNAPSHOT = f"{_ONE}/impact-snapshots/{{snapshot_id}}"
_CARD = f"{_ONE}/sponsorship-cards/{{card_id}}"
_POLICIES = "donors/named-sponsorship-policies"

ROUTES: tuple[Route, ...] = (
    route("donors", "donors", GET=partners.list_donors, POST=partners.create_donor),
    route(_POLICIES, "sponsorship-policies", GET=sponsorship.list_policies, POST=sponsorship.propose_policy),
    route(f"{_POLICIES}/{{policy_id}}/approve", "sponsorship-policy-approve", POST=sponsorship.approve_policy),
    route(f"{_POLICIES}/{{policy_id}}/end", "sponsorship-policy-end", POST=sponsorship.end_policy),
    route(_ONE, "donor", GET=partners.get_donor, PATCH=partners.update_donor),
    route(f"{_ONE}/archive", "donor-archive", POST=partners.archive_donor),
    route(f"{_ONE}/named-sponsorship", "donor-named-sponsorship", POST=partners.set_named_sponsorship),
    route(
        f"{_ONE}/funded-programmes",
        "donor-programmes",
        GET=partners.list_funded_programmes,
        POST=partners.fund_programme,
    ),
    route(f"{_PROGRAMME}/end", "donor-programme-end", POST=partners.end_funding),
    route(f"{_PROGRAMME}/milestones", "donor-milestones", POST=partners.add_milestone),
    route(f"{_ONE}/milestones/{{milestone_id}}/reach", "donor-milestone-reach", POST=partners.reach_milestone),
    route(
        f"{_ONE}/impact-snapshots",
        "donor-snapshots",
        GET=snapshots.list_snapshots,
        POST=snapshots.prepare_snapshot,
    ),
    route(f"{_SNAPSHOT}/publish", "donor-snapshot-publish", POST=snapshots.publish_snapshot),
    route(f"{_SNAPSHOT}/discard", "donor-snapshot-discard", POST=snapshots.discard_snapshot),
    route(f"{_ONE}/consenting-adults", "donor-consenting-adults", GET=sponsorship.list_consenting),
    route(
        f"{_ONE}/consenting-adults/{{beneficiary_id}}/end",
        "donor-consent-end",
        POST=sponsorship.end_consent_on_request,
    ),
    route(f"{_ONE}/sponsorship-cards", "donor-cards", GET=sponsorship.list_cards, POST=sponsorship.prepare_card),
    route(f"{_CARD}/approve", "donor-card-approve", POST=sponsorship.approve_card),
    route(f"{_CARD}/withdraw", "donor-card-withdraw", POST=sponsorship.withdraw_card),
    route("donor-portal/overview", "donor-portal", GET=portal.overview),
    route(
        "portal/sponsorship-consents",
        "portal-sponsorship",
        GET=sponsorship.list_own,
        POST=sponsorship.grant_consent,
    ),
    route("portal/sponsorship-consents/revoke", "portal-sponsorship-revoke", POST=sponsorship.revoke_consent),
)
