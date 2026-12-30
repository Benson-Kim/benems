"""The chart of accounts a new installation starts with. People add accounts to it and rename them later.

A database that has been migrated already holds these rows, so changing one takes a migration of its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_WITHOUT = "WITHOUT_DONOR_RESTRICTIONS"
_WITH = "WITH_DONOR_RESTRICTIONS"
_PROGRAMMES = "PROGRAMME_SERVICES"
_MANAGEMENT = "MANAGEMENT_AND_GENERAL"
_FUNDRAISING = "FUNDRAISING"


@dataclass(frozen=True, slots=True)
class Account:
    code: str
    name: str
    account_type: str
    normal_balance: str
    net_asset_class: str = "NOT_APPLICABLE"
    functional_expense_class: str = "NOT_APPLICABLE"
    currency_lock: str = ""
    parent: str = ""
    is_posting_allowed: bool = True
    is_system_control: bool = False


def _asset(code: str, name: str, currency: str = "", *, control: bool = False) -> Account:
    return Account(code, name, "ASSET", "DEBIT", currency_lock=currency, is_system_control=control)


def _liability(code: str, name: str, currency: str = "") -> Account:
    return Account(code, name, "LIABILITY", "CREDIT", currency_lock=currency)


def _net_assets(code: str, name: str, restriction: str, normal: str = "CREDIT") -> Account:
    return Account(code, name, "NET_ASSETS", normal, net_asset_class=restriction)


def _revenue(code: str, name: str, restriction: str = _WITHOUT) -> Account:
    return Account(code, name, "REVENUE", "CREDIT", net_asset_class=restriction)


def _expense(code: str, name: str, function: str, **extra: Any) -> Account:
    return Account(code, name, "EXPENSE", "DEBIT", functional_expense_class=function, **extra)


# A parent comes before its children.
ACCOUNTS = (
    _asset("1010-USD", "Bank account in US dollars", "USD", control=True),
    _asset("1015-EUR", "Bank account in euros", "EUR", control=True),
    _asset("1016-GBP", "Bank account in pounds sterling", "GBP", control=True),
    _asset("1020-KES", "Bank account in Kenya shillings", "KES", control=True),
    _asset("1030-KES", "Mobile money", "KES"),
    _asset("1035-KES", "Petty cash", "KES"),
    _asset("1095-USD", "Currency exchange position in US dollars", "USD"),
    _asset("1095-EUR", "Currency exchange position in euros", "EUR"),
    _asset("1095-GBP", "Currency exchange position in pounds sterling", "GBP"),
    _asset("1095-KES", "Currency exchange position in Kenya shillings", "KES"),
    _asset("1210-GRANTS", "Grants receivable"),
    _asset("1250", "Event income receivable"),
    _asset("1255", "Scholarship refunds receivable"),
    _asset("1260", "Imprest and staff advances"),
    _liability("2010", "Accounts payable"),
    _liability("2110", "Accrued expenses"),
    _liability("2220-KES", "Payroll and statutory deductions payable", "KES"),
    _liability("2310-GRANTS", "Refundable grant advances"),
    _net_assets("3100", "Net assets without donor restrictions", _WITHOUT),
    _net_assets("3200", "Net assets with donor restrictions", _WITH),
    _net_assets("3310", "Net assets released from restriction, received", _WITHOUT),
    _net_assets("3320", "Net assets released from restriction, given up", _WITH, "DEBIT"),
    _revenue("4010", "Contributions"),
    _revenue("4020", "Contributions with donor restrictions", _WITH),
    _revenue("4120", "Grants with donor restrictions", _WITH),
    _revenue("4190", "Event income"),
    _revenue("4195", "Other income"),
    _revenue("4410", "Realised exchange gains"),
    _revenue("4450", "Unrealised exchange gains"),
    _expense("5110", "Scholarships", _PROGRAMMES),
    _expense("5120", "Student and community support", _PROGRAMMES),
    _expense("5210", "Event travel and accommodation", _PROGRAMMES),
    _expense("5220", "Event meals, venues and materials", _PROGRAMMES),
    _expense("5310", "Other event costs", _PROGRAMMES),
    _expense("5400", "Management and general", _MANAGEMENT, is_posting_allowed=False),
    _expense("5410", "Office and administration", _MANAGEMENT, parent="5400"),
    _expense("5710", "Fundraising campaigns", _FUNDRAISING),
    _expense("5720", "Donor relations", _FUNDRAISING),
    _expense("5795", "Realised exchange losses", _MANAGEMENT),
    _expense("5796", "Unrealised exchange losses", _MANAGEMENT),
    _expense("5810", "Bank and wire transfer fees", _MANAGEMENT),
    _expense("5820", "Fund pool withdrawals to classify", _MANAGEMENT),
    _expense("5910", "Grant overhead", _MANAGEMENT),
)


def seed(accounts: Any) -> None:
    """Add the accounts that are missing. ``accounts`` is the model's manager, as the caller's migration knows it."""
    held = dict(accounts.values_list("code", "pk"))
    for account in ACCOUNTS:
        if account.code in held:
            continue
        row = accounts.create(
            code=account.code,
            name=account.name,
            account_type=account.account_type,
            normal_balance=account.normal_balance,
            parent_id=held[account.parent] if account.parent else None,
            net_asset_class=account.net_asset_class,
            functional_expense_class=account.functional_expense_class,
            currency_lock=account.currency_lock,
            is_posting_allowed=account.is_posting_allowed,
            is_system_control=account.is_system_control,
        )
        held[account.code] = row.pk
