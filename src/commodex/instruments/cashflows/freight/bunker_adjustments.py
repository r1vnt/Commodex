"""Fuel-price adjustments, bunker adjustment factor (BAF) clauses, and ROB bunker settlements."""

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
    "BunkerClauseKind",
    "BunkerAdjustmentSpec",
    "build_bunker_adjustment_cashflow",
)


class BunkerClauseKind(StrEnum):
    """Contractual fuel-adjustment or bunker settlement mechanism."""

    INDEX_DIFFERENTIAL = "index_differential"
    PERCENTAGE_SURCHARGE = "percentage_surcharge"
    CONSUMPTION_PASS_THROUGH = "consumption_pass_through"
    ROB_DELIVERY_SETTLEMENT = "rob_delivery_settlement"


@dataclass(frozen=True, slots=True, kw_only=True)
class BunkerAdjustmentSpec:
    """Fuel-price adjustment clause (BAF) or bunker consumption/ROB settlement specification."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    charterer_or_shipper: PartyReference
    carrier_or_owner: PartyReference
    payment_date: date | None
    clause_kind: BunkerClauseKind
    base_bunker_price: Decimal | None = None
    actual_bunker_price: Decimal | None = None
    bunker_quantity_or_factor: Decimal | None = None
    base_freight_amount: Decimal | None = None
    surcharge_fraction: Decimal | None = None
    allow_negative_adjustment: bool = True
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        ck = (
            self.clause_kind
            if isinstance(self.clause_kind, BunkerClauseKind)
            else BunkerClauseKind(str(self.clause_kind))
        )
        object.__setattr__(self, "clause_kind", ck)
        for attr in ("base_bunker_price", "actual_bunker_price", "bunker_quantity_or_factor", "base_freight_amount", "surcharge_fraction"):
            raw = getattr(self, attr)
            if raw is not None:
                object.__setattr__(self, attr, _exact_decimal(raw, attr))

    def compute_signed_adjustment(self) -> Decimal:
        """Signed adjustment in charterer-to-owner convention (negative = credit back to charterer)."""
        ck = self.clause_kind
        if ck is BunkerClauseKind.INDEX_DIFFERENTIAL:
            if self.base_bunker_price is None or self.actual_bunker_price is None or self.bunker_quantity_or_factor is None:
                raise ValueError("INDEX_DIFFERENTIAL requires base_bunker_price, actual_bunker_price, and bunker_quantity_or_factor")
            diff = self.actual_bunker_price - self.base_bunker_price
            if not self.allow_negative_adjustment and diff < Decimal("0"):
                diff = Decimal("0")
            return diff * self.bunker_quantity_or_factor

        if ck is BunkerClauseKind.PERCENTAGE_SURCHARGE:
            if self.base_freight_amount is None or self.surcharge_fraction is None:
                raise ValueError("PERCENTAGE_SURCHARGE requires base_freight_amount and surcharge_fraction")
            return self.base_freight_amount * self.surcharge_fraction

        if ck in (BunkerClauseKind.CONSUMPTION_PASS_THROUGH, BunkerClauseKind.ROB_DELIVERY_SETTLEMENT):
            if self.actual_bunker_price is None or self.bunker_quantity_or_factor is None:
                raise ValueError(f"{ck.value} requires actual_bunker_price and bunker_quantity_or_factor")
            return self.actual_bunker_price * self.bunker_quantity_or_factor

        raise ValueError(f"Unsupported BunkerClauseKind: {ck!r}")


def build_bunker_adjustment_cashflow(
    spec: BunkerAdjustmentSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Compute bunker fuel-adjustment cashflow (reverses direction automatically when fuel drops below base)."""
    if not isinstance(spec, BunkerAdjustmentSpec):
        raise TypeError(f"Expected BunkerAdjustmentSpec, got {type(spec).__name__}")
    signed = spec.compute_signed_adjustment()
    meta = replace(
        spec.metadata,
        attributes={**dict(spec.metadata.attributes), "bunker_clause_kind": spec.clause_kind.value},
    )
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.charterer_or_shipper,
            receiver=spec.carrier_or_owner,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_amount=signed,
            cashflow_type=CashFlowType.BUNKER_ADJUSTMENT,
            economic_purpose=EconomicPurpose.SERVICE_CHARGE,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.charterer_or_shipper,
    )
