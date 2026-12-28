"""What a document is for decides who may add and open it, by the actions that govern that kind of record."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import SensitivityTier


class Purpose(StrEnum):
    REPORT_CARD = "report_card"
    BENEFICIARY_FILE = "beneficiary_file"
    RECEIPT = "receipt"
    SUPPORT_CASE = "support_case"
    SURVEY_EVIDENCE = "survey_evidence"
    DONOR_REPORT = "donor_report"


@dataclass(frozen=True, slots=True)
class PurposeRule:
    action: Action
    sensitivity: SensitivityTier
    # Who may add files, where the people who open them may not.
    add_action: Action | None = None

    @property
    def adding(self) -> Action:
        return self.add_action or self.action


PURPOSE_RULES: Mapping[Purpose, PurposeRule] = {
    Purpose.REPORT_CARD: PurposeRule(Action.EDUCATION_RECORD, SensitivityTier.STANDARD),
    Purpose.BENEFICIARY_FILE: PurposeRule(Action.BENEFICIARY_NOTE, SensitivityTier.STANDARD),
    Purpose.RECEIPT: PurposeRule(Action.BUDGET_EDIT, SensitivityTier.STANDARD),
    Purpose.SUPPORT_CASE: PurposeRule(Action.BENEFICIARY_SUPPORT_CASE, SensitivityTier.SAFEGUARDING),
    Purpose.SURVEY_EVIDENCE: PurposeRule(Action.SURVEY_EVIDENCE, SensitivityTier.STANDARD),
    Purpose.DONOR_REPORT: PurposeRule(Action.DONOR_REPORT_OPEN, SensitivityTier.STANDARD, Action.DONOR_MANAGE),
}
