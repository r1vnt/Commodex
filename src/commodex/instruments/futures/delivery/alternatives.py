"""Alternatives to standard delivery: ADP, EFP and agreed cash substitution.

* **Alternative delivery procedure (ADP).** After assignment, the matched
  buyer and seller agree to deliver on other terms. The exchange delivery
  obligation is released and its guarantee ends; the commercial terms are
  supplied and only referenced.
* **Exchange for physical (EFP).** Before assignment, the futures position is
  closed against a physical transaction, through the ledger's existing
  exchange-for-related event. After assignment an EFP is no longer possible;
  use ADP.
* **Cash substitution.** The parties agree to settle the obligation in cash
  instead of delivering, at a supplied amount.

None of these are decided here; each needs both parties' agreement on record.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.settlement.alternative import AlternativeSettlementMechanism
from ...base.types import InstrumentReference
from ...cashflows.base import CashFlow
from ...cashflows.contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ...cashflows.enums import CustomCashFlowType
from ...cashflows.metadata import CashFlowMetadata
from ...cashflows.references import PartyReference
from ..exceptions import FuturesValidationError
from ..positions.ledger import PositionEvent, PositionLedger
from ..types import exact_decimal

__all__ = ["CASH_SUBSTITUTION", "AlternativeDelivery", "AlternativeKind", "efp_before_assignment"]

CASH_SUBSTITUTION = CustomCashFlowType(code="futures_delivery_cash_substitution")


class AlternativeKind(StrEnum):
    ADP = "alternative_delivery_procedure"
    EFP = "exchange_for_physical"
    CASH_SUBSTITUTION = "cash_substitution"

    @property
    def mechanism(self) -> AlternativeSettlementMechanism:
        return {AlternativeKind.ADP: AlternativeSettlementMechanism.ALTERNATIVE_DELIVERY_PROCEDURE,
                AlternativeKind.EFP: AlternativeSettlementMechanism.EXCHANGE_FOR_PHYSICAL,
                AlternativeKind.CASH_SUBSTITUTION: AlternativeSettlementMechanism.CASH_SUBSTITUTION}[self]


@dataclass(frozen=True, slots=True, kw_only=True)
class AlternativeDelivery:
    """An agreed alternative that replaces a delivery obligation created by assignment."""

    alternative_id: str
    kind: AlternativeKind
    instrument_id: str
    obligation_id: str
    seller: PartyReference
    buyer: PartyReference
    agreed_at: datetime
    agreement_reference: str  # both parties' agreement, on record
    exchange_notified_at: datetime | None = None
    cash_amount: Decimal | None = None  # cash substitution: paid by the buyer if positive
    currency: str | None = None
    related: InstrumentReference | None = None  # the commercial transaction, for ADP

    def __post_init__(self):
        object.__setattr__(self, "kind", AlternativeKind(self.kind))
        if self.kind is AlternativeKind.EFP:
            raise FuturesValidationError("An EFP replaces a futures position before assignment; once an obligation "
                                         "exists use ADP (see efp_before_assignment)")
        if not self.agreement_reference.strip():
            raise FuturesValidationError("An alternative needs both parties' agreement on record")
        if not isinstance(self.agreed_at, datetime) or self.agreed_at.utcoffset() is None:
            raise FuturesValidationError("agreed_at must be timezone-aware")
        if self.kind is AlternativeKind.CASH_SUBSTITUTION:
            if self.cash_amount is None or not self.currency:
                raise FuturesValidationError("A cash substitution states the agreed amount and currency")
            object.__setattr__(self, "cash_amount", exact_decimal(self.cash_amount, "cash_amount"))
        elif self.cash_amount is not None:
            raise FuturesValidationError("Only a cash substitution carries a cash amount")

    @property
    def mechanism(self) -> AlternativeSettlementMechanism:
        return self.kind.mechanism

    @property
    def releases_exchange_guarantee(self) -> bool:
        return True

    def cashflow(self, *, payment_date: date | None) -> CashFlow | None:
        """The substituted cash amount as a cash flow; None for ADP."""
        if self.kind is not AlternativeKind.CASH_SUBSTITUTION:
            return None
        payer, receiver = (self.buyer, self.seller) if self.cash_amount >= 0 else (self.seller, self.buyer)
        return build_fixed_cashflow(FixedCashFlowSpec(
            cashflow_id=self.alternative_id, instrument_id=self.instrument_id,
            currency=self.currency, payer=payer, receiver=receiver, payment_date=payment_date,
            fixed_amount=abs(self.cash_amount), cashflow_type=CASH_SUBSTITUTION, obligation_id=self.obligation_id,
            metadata=CashFlowMetadata(attributes={"agreement_reference": self.agreement_reference})),
            perspective_party=self.buyer)


def efp_before_assignment(ledger: PositionLedger, *, event_id: str, account_id, instrument, contracts: int, price,
                          physical: InstrumentReference, occurred_at: datetime,
                          recorded_at: datetime | None = None) -> PositionLedger:
    """Close ``contracts`` (signed: negative sells a long) against a physical transaction before assignment."""
    if type(contracts) is not int or not contracts:
        raise FuturesValidationError("An EFP moves a non-zero whole number of contracts")
    holding = ledger.holding(account_id, instrument, occurred_at)
    if (contracts < 0 and holding.long_contracts < -contracts) or (contracts > 0 and holding.short_contracts < contracts):
        raise FuturesValidationError("An EFP for delivery closes contracts the account holds")
    return ledger.append(PositionEvent(
        event_id=event_id, kind="exchange_for_related", account_id=account_id, instrument=instrument,
        occurred_at=occurred_at, recorded_at=recorded_at or occurred_at, contracts=contracts,
        effect=ledger._effect(account_id, "close"), price=exact_decimal(price, "price"), related=physical,
        note="exchange for physical"))
