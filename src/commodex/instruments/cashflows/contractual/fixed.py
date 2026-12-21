"""Predetermined fixed amounts and fixed-unit-price contractual cashflows (``C = P_fixed * Q``)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ...payoffs.linear.fixed import FixedPayoff
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, CustomCashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference, PayoffReference
from ..resolution import resolve_payoff_result_to_cashflow

__all__ = (
    "FixedCashFlowSpec",
    "build_fixed_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FixedCashFlowSpec:
    """Declarative specification for a predetermined monetary amount or fixed-price quantity payment."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    fixed_amount: Decimal | None = None
    fixed_price: Decimal | None = None
    quantity: Decimal | None = None
    cashflow_type: CashFlowType | CustomCashFlowType = CashFlowType.FIXED
    economic_purpose: EconomicPurpose | None = None
    determination_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    payoff_id: str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        has_amt = self.fixed_amount is not None
        has_pq = self.fixed_price is not None or self.quantity is not None
        if has_amt == has_pq:
            raise ValueError("FixedCashFlowSpec requires either fixed_amount OR (fixed_price and quantity)")
        if has_amt:
            object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "fixed_amount"))
        else:
            if self.fixed_price is None or self.quantity is None:
                raise ValueError("Both fixed_price and quantity must be supplied for fixed-unit-price payment")
            price = _exact_decimal(self.fixed_price, "fixed_price")
            qty = _exact_decimal(self.quantity, "quantity")
            if qty < Decimal("0"):
                raise ValueError(f"quantity must be >= 0 (got {qty})")
            object.__setattr__(self, "fixed_price", price)
            object.__setattr__(self, "quantity", qty)

    def to_payoff(self) -> FixedPayoff:
        """Build the underlying :class:`FixedPayoff` in ``payoffs/`` (no duplicated pricing logic)."""
        ccy = str(CurrencyCode(str(self.currency)))
        pid = self.payoff_id or f"payoff:fixed:{self.cashflow_id}"
        if self.fixed_amount is not None:
            return FixedPayoff(payoff_id=pid, amount=self.fixed_amount, currency=ccy)
        assert self.fixed_price is not None and self.quantity is not None
        return FixedPayoff(
            payoff_id=pid,
            amount=self.fixed_price,
            contract_multiplier=self.quantity,
            currency=ccy,
        )


def build_fixed_cashflow(
    spec: FixedCashFlowSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Evaluate ``spec`` through ``payoffs.linear.FixedPayoff`` and return an immutable :class:`CashFlow`."""
    if not isinstance(spec, FixedCashFlowSpec):
        raise TypeError(f"Expected FixedCashFlowSpec, got {type(spec).__name__}")
    payoff = spec.to_payoff()
    result = payoff.evaluate()
    formula = "C = amount" if spec.fixed_amount is not None else "C = P_fixed * Q"
    known_inputs = (
        {"fixed_amount": spec.fixed_amount}
        if spec.fixed_amount is not None
        else {"fixed_price": spec.fixed_price, "quantity": spec.quantity}
    )
    ref = PayoffReference(
        payoff_id=str(payoff.payoff_id),
        payoff_type="fixed",
        is_linear=True,
        formula_reference=formula,
        currency=str(CurrencyCode(str(spec.currency))),
    )
    return resolve_payoff_result_to_cashflow(
        result,
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=spec.cashflow_type,
        currency=spec.currency,
        payment_date=spec.payment_date,
        nominal_payer=spec.payer,
        nominal_receiver=spec.receiver,
        perspective_party=perspective_party,
        payoff_reference=ref,
        formula=formula,
        determination_date=spec.determination_date,
        accrual_start=spec.accrual_start,
        accrual_end=spec.accrual_end,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        economic_purpose=spec.economic_purpose,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=spec.metadata,
        known_inputs=known_inputs,
    )
