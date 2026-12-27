from django.apps import AppConfig


class DonorsConfig(AppConfig):
    name = "apps.donors"
    label = "donors"

    def ready(self) -> None:
        from apps.beneficiaries.services.merge_steps import register_merge_check
        from apps.donors.merge import require_no_open_sponsorship
        from apps.donors.services.access import is_closed_to, represents, why_no_donor_access
        from apps.donors.services.snapshots import DonorCohorts, remove_lapsed
        from apps.filestore.worker import register_chore
        from apps.identity.services.place_rules import (
            register_closed_role,
            register_ended_access,
            register_representatives,
        )
        from apps.publications.services.membership import compare_with

        compare_with("donors", DonorCohorts())
        register_chore("donors", remove_lapsed)
        register_closed_role("access_to_a_closed_donor", why_no_donor_access)
        register_ended_access("a_closed_donor", is_closed_to)
        register_representatives("donors", represents)
        register_merge_check("donors.sponsorship", require_no_open_sponsorship)
