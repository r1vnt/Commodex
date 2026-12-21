"""Commodity production, volume, gross-revenue, and net-smelter-return (NSR) royalty cashflows."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference

__all__ = (
    "RoyaltyBasis",
    "RoyaltyCashFlowSpec",
    "build_royalty_cashflow",
)


class RoyaltyBasis(StrEnum):
    """Contractual calculation basis for a commodity royalty."""

    VOLUME_PER_UNIT = "volume_per_unit"
    GROSS_REVENUE = "gross_revenue"
    NET_SMELTER_RETURN = "net_smelter_return"


@dataclass(frozen=True, slots=True, kw_only=True)
class RoyaltyCashFlowSpec:
    """Mining, oil/gas, or agricultural royalty cashflow specification."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    producer: PartyReference
    royalty_holder: PartyReference
    payment_date: date | None
    basis: RoyaltyBasis
    production_quantity: Decimal = Decimal("0")
    unit_royalty_rate: Decimal = Decimal("0")
    gross_revenue: Decimal = Decimal("0")
    allowable_deductions: Decimal = Decimal("0")
    royalty_percentage: Decimal = Decimal("0")
    minimum_royalty_amount: Decimal = Decimal("0")
    accrual_start: date | None = None
    accrual_end: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        b = self.basis if isinstance(self.basis, RoyaltyBasis) else RoyaltyBasis(str(self.basis))
        object.__setattr__(self, "basis", b)
        for attr in ("production_quantity", "unit_royalty_rate", "gross_revenue", "allowable_deductions", "royalty_percentage", "minimum_royalty_amount"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)


def build_royalty_cashflow(
    spec: RoyaltyCashFlowSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Compute volume, gross-revenue, or net-smelter-return royalty cashflow with optional minimum floor."""
    if not isinstance(spec, RoyaltyCashFlowSpec):
        raise TypeError(f"Expected RoyaltyCashFlowSpec, got {type(spec).__name__}")
    if spec.basis is RoyaltyBasis.VOLUME_PER_UNIT:
        raw = spec.production_quantity * spec.unit_royalty_rate
    elif spec.basis is RoyaltyBasis.GROSS_REVENUE:
        raw = spec.gross_revenue * spec.royalty_percentage
    else:
        net_return = max(spec.gross_revenue - spec.allowable_deductions, Decimal("0"))
        raw = net_return * spec.royalty_percentage

    amount = max(raw, spec.minimum_royalty_amount)
    meta = replace(spec.metadata, attributes={**dict(spec.metadata.attributes), "royalty_basis": spec.basis.value})
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.producer,
            receiver=spec.royalty_holder,
            payment_date=spec.payment_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            fixed_amount=amount,
            cashflow_type=CashFlowType.ROYALTY,
            economic_purpose=EconomicPurpose.SERVICE_CHARGE,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.producer,
    )
