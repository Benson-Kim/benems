from django.apps import AppConfig


class FinanceConfig(AppConfig):
    name = "apps.finance"
    label = "finance"

    def ready(self) -> None:
        from apps.beneficiaries.services.merge_steps import register_merge_check, register_merge_step
        from apps.documents.domain.purposes import Purpose
        from apps.documents.services.subjects import register_subject
        from apps.exports.domain.datasets import register_dataset
        from apps.finance import merge
        from apps.finance.adapters import (
            RECORD_SUBJECT,
            BeneficiaryStudentDirectory,
            financial_record_scope,
            register_rate_source,
            register_student_directory,
        )
        from apps.finance.exports import DATASETS
        from apps.finance.selectors.committee_budgets import SharedBudgets
        from apps.finance.services.encumbrances import settle_reservations
        from apps.finance.services.rates import QuotedRates
        from apps.workspaces.domain.sharing import ResourceType
        from apps.workspaces.services.closing import register_closing_step
        from apps.workspaces.services.shared_records import shared_records

        register_student_directory(BeneficiaryStudentDirectory())
        register_rate_source(QuotedRates())
        shared_records.register(ResourceType.FINANCE_BUDGET, SharedBudgets())
        register_closing_step("finance.reservations", settle_reservations)
        register_subject(RECORD_SUBJECT, financial_record_scope, [Purpose.RECEIPT])
        register_merge_check("finance.allocations", merge.require_no_clashing_allocation)
        register_merge_step("finance.allocations", merge.move_open_allocations)
        for dataset in DATASETS:
            register_dataset(dataset)
