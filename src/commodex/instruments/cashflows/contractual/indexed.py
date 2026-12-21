"""Benchmark-linked indexed contractual cashflows (``C = Q * (a * I + b)``) via ``payoffs.linear.IndexedLinearPayoff``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from ...payoffs.context import PayoffContext
from ...payoffs.linear.indexed import IndexComponentSpec, IndexedLinearPayoff
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, CustomCashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference, PayoffReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow

__all__ = (
    "IndexedCashFlowSpec",
    "build_indexed_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexedCashFlowSpec:
    """Benchmark-indexed payment ``C = Q * (a * I + b)`` (or multi-index weighted benchmark formula)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    benchmark_key: str | None = None
    multiplier: Decimal = Decimal("1")
    differential: Decimal = Decimal("0")
    components: tuple[IndexComponentSpec, ...] = ()
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    allow_negative_price: bool = True
    cashflow_type: CashFlowType | CustomCashFlowType = CashFlowType.INDEXED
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
        if self.benchmark_key is None and not self.components:
            raise ValueError("IndexedCashFlowSpec requires either benchmark_key or components")
        if self.benchmark_key is not None and self.components:
            raise ValueError("Supply either benchmark_key or explicit components, not both")
        if self.benchmark_key is not None:
            object.__setattr__(self, "benchmark_key", _text(self.benchmark_key, "benchmark_key"))
        object.__setattr__(self, "multiplier", _exact_decimal(self.multiplier, "multiplier"))
        object.__setattr__(self, "differential", _exact_decimal(self.differential, "differential"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("IndexedCashFlowSpec requires either quantity or quantity_reference")
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError(f"quantity must be >= 0 (got {q})")
            object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        object.__setattr__(self, "components", tuple(self.components))

    def to_payoff(self) -> IndexedLinearPayoff:
        """Build the underlying :class:`IndexedLinearPayoff` implementing ``C = Q * (a * I + b)``."""
        ccy = str(CurrencyCode(str(self.currency)))
        pid = self.payoff_id or f"payoff:indexed:{self.cashflow_id}"
        comps = (
            self.components
            if self.components
            else (IndexComponentSpec(index_key=self.benchmark_key or "", weight=self.multiplier),)
        )
        return IndexedLinearPayoff(
            payoff_id=pid,
            components=comps,
            quantity=self.quantity,
            quantity_reference=self.quantity_reference,
            spread=self.differential,
            strike_price=Decimal("0"),
            allow_negative_prices=self.allow_negative_price,
            currency=ccy,
        )


def build_indexed_cashflow(
    spec: IndexedCashFlowSpec,
    *,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Evaluate ``C = Q * (a * I + b)`` through ``payoffs.linear.IndexedLinearPayoff``."""
    if not isinstance(spec, IndexedCashFlowSpec):
        raise TypeError(f"Expected IndexedCashFlowSpec, got {type(spec).__name__}")
    payoff = spec.to_payoff()
    ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=observations)
    result = payoff.evaluate(ctx)
    formula = "C = Q * (a * I + b)"
    ref = PayoffReference(
        payoff_id=str(payoff.payoff_id),
        payoff_type="indexed",
        is_linear=True,
        formula_reference=formula,
        currency=str(CurrencyCode(str(spec.currency))),
    )
    known = dict(observations or {})
    known["multiplier"] = spec.multiplier
    known["differential"] = spec.differential
    if spec.quantity is not None:
        known["quantity"] = spec.quantity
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
        known_inputs=known,
    )
