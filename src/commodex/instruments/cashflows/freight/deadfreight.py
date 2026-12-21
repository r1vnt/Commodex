"""Deadfreight cashflows for unused contracted cargo capacity."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference

__all__ = (
    "DeadfreightSpec",
    "DeadfreightResult",
    "build_deadfreight_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeadfreightSpec:
    """Deadfreight charge for loading less than minimum contracted cargo capacity."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    charterer: PartyReference
    owner: PartyReference
    payment_date: date | None
    minimum_cargo_quantity: Decimal
    loaded_cargo_quantity: Decimal
    freight_rate_per_unit: Decimal
    saved_loading_expenses_per_unit: Decimal = Decimal("0")
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        for attr in ("minimum_cargo_quantity", "loaded_cargo_quantity", "freight_rate_per_unit", "saved_loading_expenses_per_unit"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeadfreightResult:
    """Unused contracted cargo quantity, net deadfreight rate, and generated cashflow."""

    unused_capacity_quantity: Decimal
    net_deadfreight_rate: Decimal
    cashflow: CashFlow


def build_deadfreight_cashflow(
    spec: DeadfreightSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> DeadfreightResult:
    """Compute deadfreight: ``max(Q_min - Q_loaded, 0) * max(R_freight - R_saved_expenses, 0)``."""
    if not isinstance(spec, DeadfreightSpec):
        raise TypeError(f"Expected DeadfreightSpec, got {type(spec).__name__}")
    unused = max(spec.minimum_cargo_quantity - spec.loaded_cargo_quantity, Decimal("0"))
    net_rate = max(spec.freight_rate_per_unit - spec.saved_loading_expenses_per_unit, Decimal("0"))
    amount = unused * net_rate

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "unused_capacity_quantity": str(unused),
            "net_deadfreight_rate": str(net_rate),
        },
    )
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.charterer,
            receiver=spec.owner,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_amount=amount,
            cashflow_type=CashFlowType.DEADFREIGHT,
            economic_purpose=EconomicPurpose.COMPENSATION,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.charterer,
    )
    return DeadfreightResult(unused_capacity_quantity=unused, net_deadfreight_rate=net_rate, cashflow=cf)
