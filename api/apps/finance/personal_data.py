from __future__ import annotations

from apps.platform.services.personal_data import PersonalData, registry

_MONEY = "Describes what money is for, not a person"
_FINAL = "Part of the financial record, which is final once the money is settled"

registry.declare(
    PersonalData("finance.FundPool", keep={"name": _MONEY}),
    PersonalData("finance.EventBudgetLine", keep={"description": _MONEY}),
    PersonalData(
        "finance.MissionAllocation",
        keep={"purpose": _MONEY, "need": _MONEY, "school_kind": "A fixed code", "closed_reason": _FINAL},
    ),
    PersonalData("finance.FundMovement", keep={"reason": _FINAL}),
)
