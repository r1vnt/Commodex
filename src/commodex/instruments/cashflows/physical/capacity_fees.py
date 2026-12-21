"""Physical capacity reservation, utilisation, availability, and overrun cashflows."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference

__all__ = (
    "CapacityChargeKind",
    "CapacityFeeSpec",
    "build_capacity_fee_cashflow",
)


class CapacityChargeKind(StrEnum):
    """Contractual capacity billing component."""

    RESERVATION = "reservation"
    UTILISATION = "utilisation"
    AVAILABILITY = "availability"
    OVERRUN = "overrun"


_KIND_TO_CF_TYPE = {
    CapacityChargeKind.RESERVATION: CashFlowType.CAPACITY_RESERVATION,
    CapacityChargeKind.UTILISATION: CashFlowType.CAPACITY_UTILISATION,
    CapacityChargeKind.AVAILABILITY: CashFlowType.CAPACITY_AVAILABILITY,
    CapacityChargeKind.OVERRUN: CashFlowType.CAPACITY_OVERRUN,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class CapacityFeeSpec:
    """Capacity charge respecting explicit rate time basis (e.g. EUR/MW/month vs EUR/MWh)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    shipper_or_buyer: PartyReference
    operator_or_provider: PartyReference
    payment_date: date | None
    kind: CapacityChargeKind
    billable_capacity: Decimal
    rate: Decimal
    rate_time_basis: str
    duration_units: Decimal = Decimal("1")
    availability_factor: Decimal = Decimal("1")
    accrual_start: date | None = None
    accrual_end: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, CapacityChargeKind) else CapacityChargeKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "rate_time_basis", _text(self.rate_time_basis, "rate_time_basis"))
        for attr in ("billable_capacity", "rate", "duration_units", "availability_factor"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)


def build_capacity_fee_cashflow(
    spec: CapacityFeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Calculate capacity fee ``billable_capacity * rate * duration_units * availability_factor``."""
    if not isinstance(spec, CapacityFeeSpec):
        raise TypeError(f"Expected CapacityFeeSpec, got {type(spec).__name__}")
    amount = spec.billable_capacity * spec.rate * spec.duration_units * spec.availability_factor
    cf_type = _KIND_TO_CF_TYPE[spec.kind]
    ep = EconomicPurpose.COMPENSATION if spec.kind is CapacityChargeKind.OVERRUN else EconomicPurpose.SERVICE_CHARGE
    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "capacity_charge_kind": spec.kind.value,
            "rate_time_basis": spec.rate_time_basis,
        },
    )
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.shipper_or_buyer,
            receiver=spec.operator_or_provider,
            payment_date=spec.payment_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            fixed_amount=amount,
            cashflow_type=cf_type,
            economic_purpose=ep,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.shipper_or_buyer,
    )
