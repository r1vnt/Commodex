"""Ship-or-pay transportation shortfall calculations and distinct non-monetary make-up entitlements (Section 8.4)."""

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
from .make_up import MakeUpEntitlement

__all__ = (
    "ShipOrPaySpec",
    "ShipOrPayResult",
    "evaluate_ship_or_pay",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ShipOrPaySpec:
    """Contractual ship-or-pay minimum transportation throughput commitment."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    shipper: PartyReference
    carrier: PartyReference
    determination_date: date
    payment_date: date | None
    minimum_shipped_quantity: Decimal
    actual_shipped_quantity: Decimal
    exempt_quantity: Decimal = Decimal("0")
    carry_forward_applied: Decimal = Decimal("0")
    shortfall_tariff: Decimal
    grants_make_up_entitlement: bool = False
    make_up_entitlement_id: str | None = None
    make_up_expiry_date: date | None = None
    quantity_unit: str | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        for attr in ("minimum_shipped_quantity", "actual_shipped_quantity", "exempt_quantity", "carry_forward_applied", "shortfall_tariff"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)


@dataclass(frozen=True, slots=True, kw_only=True)
class ShipOrPayResult:
    """Ship-or-pay shortfall breakdown, monetary charge, and optional distinct non-monetary make-up entitlement."""

    adjusted_minimum_quantity: Decimal
    shortfall_quantity: Decimal
    excess_for_carry_forward: Decimal
    shortfall_cashflow: CashFlow
    make_up_entitlement: MakeUpEntitlement | None


def evaluate_ship_or_pay(
    spec: ShipOrPaySpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> ShipOrPayResult:
    """Evaluate ship-or-pay shortfall charge and optional make-up shipping entitlement."""
    if not isinstance(spec, ShipOrPaySpec):
        raise TypeError(f"Expected ShipOrPaySpec, got {type(spec).__name__}")

    adj_min = max(spec.minimum_shipped_quantity - spec.exempt_quantity - spec.carry_forward_applied, Decimal("0"))
    shortfall = max(adj_min - spec.actual_shipped_quantity, Decimal("0"))
    excess_cf = max(spec.actual_shipped_quantity - adj_min, Decimal("0"))
    charge = shortfall * spec.shortfall_tariff

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "adjusted_minimum_quantity": str(adj_min),
            "shortfall_quantity": str(shortfall),
            "excess_for_carry_forward": str(excess_cf),
        },
    )
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.shipper,
            receiver=spec.carrier,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            fixed_amount=charge,
            cashflow_type=CashFlowType.SHIP_OR_PAY,
            economic_purpose=EconomicPurpose.COMPENSATION,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.shipper,
    )

    entitlement: MakeUpEntitlement | None = None
    if spec.grants_make_up_entitlement and shortfall > Decimal("0"):
        entitlement = MakeUpEntitlement(
            entitlement_id=spec.make_up_entitlement_id or f"SHIP-MAKEUP-{spec.cashflow_id}",
            instrument_id=InstrumentId(str(spec.instrument_id)),
            source_shortfall_cashflow_id=cf.cashflow_id,
            holder=spec.shipper,
            obligor=spec.carrier,
            currency=CurrencyCode(str(spec.currency)),
            granted_quantity=shortfall,
            credit_price_per_unit=spec.shortfall_tariff,
            granted_on=spec.determination_date,
            expires_on=spec.make_up_expiry_date,
            unit=spec.quantity_unit,
        )

    return ShipOrPayResult(
        adjusted_minimum_quantity=adj_min,
        shortfall_quantity=shortfall,
        excess_for_carry_forward=excess_cf,
        shortfall_cashflow=cf,
        make_up_entitlement=entitlement,
    )
