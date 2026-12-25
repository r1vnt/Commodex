"""Margin account records: what is held against a futures account and what each amount means.

| Entry                             | Economic meaning                              |
|-----------------------------------|-----------------------------------------------|
| Variation, settled-to-market      | Realised daily settlement                     |
| Variation, collateralised-to-market | Collateral transfer, with interest where agreed |
| Initial margin deposit / return   | Returnable deposit, not a profit or loss      |
| Non-cash collateral               | Returnable, valued after haircut              |
| Collateral interest               | Interest on collateral-to-market balances     |

The account is append-only. Variation entries are taken from the payments
the shared engine struck, never recalculated here. Non-cash collateral is
valued from supplied market values after the agreed haircut; collateral with
no valuation is reported as unvalued and left out of the balance, never
guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.collateral.haircuts import CollateralHaircutRule
from ....core.conventions.collateral.remuneration import CashCollateralRemunerationRule
from ...cashflows.base import CashFlow
from ...cashflows.enums import EconomicPurpose
from ...cashflows.margin.variation_margin import VariationMarginResult
from ...cashflows.references import PartyReference
from ..enums import VariationTreatment
from ..exceptions import FuturesValidationError
from ..identifiers import AccountId
from ..types import exact_decimal

__all__ = [
    "CollateralValuation",
    "EconomicMeaning",
    "MarginAccount",
    "MarginBalance",
    "MarginEntry",
    "MarginEntryKind",
]


class MarginEntryKind(StrEnum):
    DEPOSIT = "deposit"  # cash posted as margin
    WITHDRAWAL = "withdrawal"  # cash returned to the account holder
    VARIATION_SETTLED = "variation_settled"
    VARIATION_COLLATERAL = "variation_collateral"
    COLLATERAL_INTEREST = "collateral_interest"
    NON_CASH_POSTED = "non_cash_posted"
    NON_CASH_RETURNED = "non_cash_returned"


class EconomicMeaning(StrEnum):
    REALISED_SETTLEMENT = "realised_settlement"  # profit or loss
    COLLATERAL = "collateral"  # held against exposure, returnable, not profit or loss
    RETURNABLE_DEPOSIT = "returnable_deposit"
    INTEREST = "interest"


_MEANING = {
    MarginEntryKind.DEPOSIT: EconomicMeaning.RETURNABLE_DEPOSIT,
    MarginEntryKind.WITHDRAWAL: EconomicMeaning.RETURNABLE_DEPOSIT,
    MarginEntryKind.VARIATION_SETTLED: EconomicMeaning.REALISED_SETTLEMENT,
    MarginEntryKind.VARIATION_COLLATERAL: EconomicMeaning.COLLATERAL,
    MarginEntryKind.COLLATERAL_INTEREST: EconomicMeaning.INTEREST,
    MarginEntryKind.NON_CASH_POSTED: EconomicMeaning.RETURNABLE_DEPOSIT,
    MarginEntryKind.NON_CASH_RETURNED: EconomicMeaning.RETURNABLE_DEPOSIT,
}


def _aware(value, name):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise FuturesValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class MarginEntry:
    """One movement in a margin account. ``amount`` is signed: positive into the account."""

    entry_id: str
    kind: MarginEntryKind
    effective_at: datetime
    recorded_at: datetime
    amount: Decimal | None = None  # cash entries
    asset_id: str | None = None  # non-cash entries
    haircut: CollateralHaircutRule | None = None
    cashflow_id: str | None = None
    call_id: str | None = None
    note: str = ""

    def __post_init__(self):
        kind = MarginEntryKind(self.kind)
        object.__setattr__(self, "kind", kind)
        _aware(self.effective_at, "effective_at")
        _aware(self.recorded_at, "recorded_at")
        non_cash = kind in (MarginEntryKind.NON_CASH_POSTED, MarginEntryKind.NON_CASH_RETURNED)
        if non_cash:
            if not self.asset_id or self.amount is not None:
                raise FuturesValidationError("A non-cash entry names its asset and carries no cash amount")
            if kind is MarginEntryKind.NON_CASH_POSTED and self.haircut is None:
                raise FuturesValidationError("Posted non-cash collateral states its haircut rule")
            return
        if self.amount is None:
            raise FuturesValidationError(f"A {kind.value} entry has a cash amount")
        amount = exact_decimal(self.amount, "amount")
        if kind is MarginEntryKind.DEPOSIT and amount <= 0:
            raise FuturesValidationError("A deposit adds cash")
        if kind is MarginEntryKind.WITHDRAWAL and amount >= 0:
            raise FuturesValidationError("A withdrawal removes cash (negative amount)")
        object.__setattr__(self, "amount", amount)

    @property
    def meaning(self) -> EconomicMeaning:
        return _MEANING[self.kind]


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralValuation:
    """A supplied market value for a non-cash collateral asset, in the account currency."""

    asset_id: str
    market_value: Decimal
    valued_at: datetime
    source: str = ""

    def __post_init__(self):
        value = exact_decimal(self.market_value, "market_value")
        if value < 0:
            raise FuturesValidationError("A market value is non-negative")
        object.__setattr__(self, "market_value", value)
        _aware(self.valued_at, "valued_at")


@dataclass(frozen=True, slots=True, kw_only=True)
class MarginBalance:
    """The account balance at a time, split by economic meaning."""

    account_id: AccountId
    currency: str
    at: datetime
    cash: Decimal
    collateral_value: Decimal  # non-cash, after haircut
    realised_settlement: Decimal
    collateral_variation: Decimal
    deposits: Decimal  # cash deposits less withdrawals
    interest: Decimal
    unvalued_assets: tuple[str, ...] = ()

    @property
    def total(self) -> Decimal:
        return self.cash + self.collateral_value

    @property
    def complete(self) -> bool:
        return not self.unvalued_assets


@dataclass(frozen=True, slots=True)
class MarginAccount:
    """An append-only margin account in one currency."""

    account_id: AccountId
    currency: str
    variation_treatment: VariationTreatment = VariationTreatment.SETTLED_TO_MARKET
    entries: tuple[MarginEntry, ...] = ()
    valuations: tuple[CollateralValuation, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        object.__setattr__(self, "variation_treatment", VariationTreatment(self.variation_treatment))
        ids = [e.entry_id for e in self.entries]
        if len(ids) != len(set(ids)):
            raise FuturesValidationError("Margin entry ids are unique")
        posted = set()
        for entry in sorted(self.entries, key=lambda e: (e.effective_at, ids.index(e.entry_id))):
            if entry.kind is MarginEntryKind.NON_CASH_POSTED:
                if entry.asset_id in posted:
                    raise FuturesValidationError(f"Asset {entry.asset_id} is already posted")
                posted.add(entry.asset_id)
            elif entry.kind is MarginEntryKind.NON_CASH_RETURNED:
                if entry.asset_id not in posted:
                    raise FuturesValidationError(f"Asset {entry.asset_id} is not held, so it cannot be returned")
                posted.remove(entry.asset_id)

    def record(self, *entries: MarginEntry) -> MarginAccount:
        return replace(self, entries=(*self.entries, *entries))

    def value(self, *valuations: CollateralValuation) -> MarginAccount:
        return replace(self, valuations=(*self.valuations, *valuations))

    def record_variation(self, payment: VariationMarginResult | CashFlow, *, entry_id: str, holder: PartyReference,
                         effective_at: datetime, recorded_at: datetime | None = None) -> MarginAccount:
        """Record a variation payment struck by the shared engine, classified by the account's treatment."""
        cashflow = payment.cashflow if isinstance(payment, VariationMarginResult) else payment
        if str(cashflow.currency) != self.currency:
            raise FuturesValidationError(f"Variation in {cashflow.currency} cannot enter a {self.currency} account")
        purpose = cashflow.economic_purpose
        treatment = self.variation_treatment
        if (purpose is EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT
                and treatment is VariationTreatment.COLLATERALISED_TO_MARKET) or (
                purpose is EconomicPurpose.COLLATERAL_MOVEMENT and treatment is VariationTreatment.SETTLED_TO_MARKET):
            raise FuturesValidationError(f"Payment {cashflow.cashflow_id} is {purpose.value}; the account is "
                                         f"{treatment.value}")
        amount = cashflow.signed_amount_for_party(holder)
        kind = MarginEntryKind.VARIATION_SETTLED if treatment is VariationTreatment.SETTLED_TO_MARKET \
            else MarginEntryKind.VARIATION_COLLATERAL
        return self.record(MarginEntry(entry_id=entry_id, kind=kind, amount=amount, effective_at=effective_at,
                                       recorded_at=recorded_at or effective_at, cashflow_id=str(cashflow.cashflow_id)))

    def _visible(self, at, known_at):
        known_at = known_at or at
        return [e for e in self.entries if e.effective_at <= at and e.recorded_at <= known_at]

    def balance(self, at: datetime, *, known_at: datetime | None = None) -> MarginBalance:
        entries = self._visible(at, known_at)

        def total(*kinds):
            return sum((e.amount for e in entries if e.kind in kinds), Decimal(0))

        held = {}
        for entry in sorted(entries, key=lambda e: e.effective_at):
            if entry.kind is MarginEntryKind.NON_CASH_POSTED:
                held[entry.asset_id] = entry.haircut
            elif entry.kind is MarginEntryKind.NON_CASH_RETURNED:
                held.pop(entry.asset_id, None)
        collateral, unvalued = Decimal(0), []
        for asset_id, haircut in sorted(held.items()):
            marks = [v for v in self.valuations if v.asset_id == asset_id and v.valued_at <= at
                     and v.valued_at <= (known_at or at)]
            if not marks:
                unvalued.append(asset_id)
                continue
            collateral += haircut.collateral_value(max(marks, key=lambda v: v.valued_at).market_value)
        cash_kinds = [k for k in MarginEntryKind if k not in (MarginEntryKind.NON_CASH_POSTED,
                                                               MarginEntryKind.NON_CASH_RETURNED)]
        return MarginBalance(
            account_id=self.account_id, currency=self.currency, at=at, cash=total(*cash_kinds),
            collateral_value=collateral, realised_settlement=total(MarginEntryKind.VARIATION_SETTLED),
            collateral_variation=total(MarginEntryKind.VARIATION_COLLATERAL),
            deposits=total(MarginEntryKind.DEPOSIT, MarginEntryKind.WITHDRAWAL),
            interest=total(MarginEntryKind.COLLATERAL_INTEREST), unvalued_assets=tuple(unvalued))

    def collateral_interest(self, rule: CashCollateralRemunerationRule, *, benchmark_rate, start: date, end: date,
                            entry_id: str, recorded_at: datetime, effective_at: datetime | None = None
                            ) -> MarginEntry | None:
        """Interest on the collateral-to-market balance over [start, end), split at each change in that balance.

        A holder who has received collateral pays interest on it (negative);
        one who has posted it receives interest. None when nothing accrues.
        """
        if self.variation_treatment is not VariationTreatment.COLLATERALISED_TO_MARKET:
            raise FuturesValidationError("Collateral interest applies to collateralised-to-market variation")
        if rule.currency.upper() != self.currency.upper():
            raise FuturesValidationError("The remuneration rule is for another currency")
        changes = sorted((e.effective_at.date(), e.amount) for e in self.entries
                         if e.kind is MarginEntryKind.VARIATION_COLLATERAL and e.recorded_at <= recorded_at)
        balance = sum((amount for day, amount in changes if day <= start), Decimal(0))
        cuts = sorted({day for day, _ in changes if start < day < end})
        interest, cursor = Decimal(0), start
        for cut in [*cuts, end]:
            if balance:
                accrued = rule.simple_interest_accrual(abs(balance), benchmark_rate, cursor, cut)
                interest += -accrued if balance > 0 else accrued
            balance += sum((amount for day, amount in changes if day == cut), Decimal(0))
            cursor = cut
        if not interest:
            return None
        moment = effective_at or recorded_at
        return MarginEntry(entry_id=entry_id, kind=MarginEntryKind.COLLATERAL_INTEREST, amount=interest,
                           effective_at=moment, recorded_at=recorded_at,
                           note=f"{rule.reference_rate_id} {start.isoformat()}..{end.isoformat()}")

