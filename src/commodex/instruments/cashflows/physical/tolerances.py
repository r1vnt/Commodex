"""Contractual physical delivery tolerance bands and out-of-tolerance excess/shortfall pricing."""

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
    "ToleranceBandSpec",
    "ToleranceEvaluationResult",
    "evaluate_delivery_tolerance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ToleranceBandSpec:
    """Contractual operational tolerance band around contracted delivery quantity."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    contracted_quantity: Decimal
    delivered_quantity: Decimal
    lower_tolerance_fraction: Decimal = Decimal("0.05")
    upper_tolerance_fraction: Decimal = Decimal("0.05")
    base_unit_price: Decimal
    excess_unit_price: Decimal | None = None
    shortfall_penalty_per_unit: Decimal = Decimal("0")
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        cq = _exact_decimal(self.contracted_quantity, "contracted_quantity")
        dq = _exact_decimal(self.delivered_quantity, "delivered_quantity")
        if cq < Decimal("0") or dq < Decimal("0"):
            raise ValueError("contracted_quantity and delivered_quantity must be >= 0")
        lt = _exact_decimal(self.lower_tolerance_fraction, "lower_tolerance_fraction")
        ut = _exact_decimal(self.upper_tolerance_fraction, "upper_tolerance_fraction")
        if lt < Decimal("0") or ut < Decimal("0") or lt > Decimal("1"):
            raise ValueError("Tolerance fractions must be non-negative (lower <= 1)")
        object.__setattr__(self, "contracted_quantity", cq)
        object.__setattr__(self, "delivered_quantity", dq)
        object.__setattr__(self, "lower_tolerance_fraction", lt)
        object.__setattr__(self, "upper_tolerance_fraction", ut)
        object.__setattr__(self, "base_unit_price", _exact_decimal(self.base_unit_price, "base_unit_price"))
        if self.excess_unit_price is not None:
            object.__setattr__(self, "excess_unit_price", _exact_decimal(self.excess_unit_price, "excess_unit_price"))
        sp = _exact_decimal(self.shortfall_penalty_per_unit, "shortfall_penalty_per_unit")
        if sp < Decimal("0"):
            raise ValueError("shortfall_penalty_per_unit must be >= 0")
        object.__setattr__(self, "shortfall_penalty_per_unit", sp)


@dataclass(frozen=True, slots=True, kw_only=True)
class ToleranceEvaluationResult:
    """Breakdown of within-tolerance quantity, out-of-tolerance excess/shortfall, and resulting adjustment cashflow."""

    lower_bound: Decimal
    upper_bound: Decimal
    within_tolerance: bool
    excess_above_tolerance: Decimal
    shortfall_below_tolerance: Decimal
    cashflow: CashFlow


def evaluate_delivery_tolerance(
    spec: ToleranceBandSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> ToleranceEvaluationResult:
    """Evaluate delivered quantity against operational tolerance band and emit any out-of-tolerance adjustment/penalty."""
    if not isinstance(spec, ToleranceBandSpec):
        raise TypeError(f"Expected ToleranceBandSpec, got {type(spec).__name__}")

    lower = spec.contracted_quantity * (Decimal("1") - spec.lower_tolerance_fraction)
    upper = spec.contracted_quantity * (Decimal("1") + spec.upper_tolerance_fraction)
    excess = max(spec.delivered_quantity - upper, Decimal("0"))
    shortfall = max(lower - spec.delivered_quantity, Decimal("0"))
    within = excess == Decimal("0") and shortfall == Decimal("0")

    if excess > Decimal("0"):
        excess_price = spec.excess_unit_price if spec.excess_unit_price is not None else spec.base_unit_price
        # Price differential on excess volume above upper tolerance (if excess_unit_price != base_unit_price)
        signed_buyer_to_seller = excess * excess_price
        cf_type = CashFlowType.QUANTITY_ADJUSTMENT
        ep = EconomicPurpose.PURCHASE_CONSIDERATION
    elif shortfall > Decimal("0"):
        # Seller compensates buyer for shortfall below lower tolerance
        signed_buyer_to_seller = -(shortfall * spec.shortfall_penalty_per_unit)
        cf_type = CashFlowType.PENALTY
        ep = EconomicPurpose.COMPENSATION
    else:
        signed_buyer_to_seller = Decimal("0")
        cf_type = CashFlowType.QUANTITY_ADJUSTMENT
        ep = EconomicPurpose.PURCHASE_CONSIDERATION

    attrs = dict(spec.metadata.attributes)
    attrs["lower_tolerance_bound"] = str(lower)
    attrs["upper_tolerance_bound"] = str(upper)
    attrs["within_tolerance"] = within
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.buyer,
            receiver=spec.seller,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_amount=signed_buyer_to_seller,
            cashflow_type=cf_type,
            economic_purpose=ep,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=replace(spec.metadata, attributes=attrs),
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.buyer,
    )
    return ToleranceEvaluationResult(
        lower_bound=lower,
        upper_bound=upper,
        within_tolerance=within,
        excess_above_tolerance=excess,
        shortfall_below_tolerance=shortfall,
        cashflow=cf,
    )
