from __future__ import annotations

from django.db import models
from django.db.models import Q

from apps.finance.domain.ledger import (
    MAX_ACCOUNT_CODE,
    MAX_ACCOUNT_NAME,
    AccountCategory,
    FunctionalExpenseClass,
    NetAssetClass,
    NormalBalance,
)
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.domain.money import Currency
from apps.platform.records import VersionedRecord

_BY_RESTRICTION = [AccountCategory.NET_ASSETS, AccountCategory.REVENUE]
_NO_FUNCTION = FunctionalExpenseClass.NOT_APPLICABLE.value
_NO_CLASS = NetAssetClass.NOT_APPLICABLE.value


class ChartOfAccount(VersionedRecord):
    """One account of the general ledger. Only its name and whether it takes entries ever change, because every
    entry already posted to it was classified by the rest."""

    code = models.CharField(max_length=MAX_ACCOUNT_CODE)
    name = models.CharField(max_length=MAX_ACCOUNT_NAME)
    account_type = models.CharField(max_length=16, choices=choices(AccountCategory))
    normal_balance = models.CharField(max_length=8, choices=choices(NormalBalance))
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    net_asset_class = models.CharField(max_length=32, choices=choices(NetAssetClass), default=_NO_CLASS)
    functional_expense_class = models.CharField(
        max_length=32, choices=choices(FunctionalExpenseClass), default=_NO_FUNCTION
    )
    # Empty when the account takes any currency.
    currency_lock = models.CharField(max_length=3, choices=choices(Currency), blank=True)
    is_posting_allowed = models.BooleanField(default=True)
    # Holds money that a fund pool counts too, so only the movement of that money may change it.
    is_system_control = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code"], name="finance_account_unique_code"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="finance_account_text_present"),
            models.CheckConstraint(
                condition=one_of("account_type", AccountCategory)
                & one_of("normal_balance", NormalBalance)
                & one_of("net_asset_class", NetAssetClass)
                & one_of("functional_expense_class", FunctionalExpenseClass)
                & (Q(currency_lock="") | one_of("currency_lock", Currency)),
                name="finance_account_known_values",
            ),
            models.CheckConstraint(
                condition=(Q(account_type=AccountCategory.EXPENSE.value) & ~Q(functional_expense_class=_NO_FUNCTION))
                | (~Q(account_type=AccountCategory.EXPENSE.value) & Q(functional_expense_class=_NO_FUNCTION)),
                name="finance_account_expenses_have_a_function",
            ),
            models.CheckConstraint(
                condition=(one_of("account_type", _BY_RESTRICTION) & ~Q(net_asset_class=_NO_CLASS))
                | (~one_of("account_type", _BY_RESTRICTION) & Q(net_asset_class=_NO_CLASS)),
                name="finance_account_restriction_recorded",
            ),
            models.CheckConstraint(
                condition=Q(is_system_control=False) | (~Q(currency_lock="") & Q(is_posting_allowed=True)),
                name="finance_account_control_is_in_one_currency",
            ),
        ]

    def __str__(self) -> str:
        return f"ChartOfAccount {self.code}"
