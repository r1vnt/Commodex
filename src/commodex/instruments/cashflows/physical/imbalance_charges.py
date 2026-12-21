"""Gas and electricity imbalance / balancing cash-out charges with single or dual pricing."""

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
    "ImbalanceChargeSpec",
    "ImbalanceChargeResult",
    "build_imbalance_charge_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ImbalanceChargeSpec:
    """Gas/power balancing cash-out specification supporting dual-pricing (short vs long imbalance)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    shipper_or_brp: PartyReference
    system_operator: PartyReference
    payment_date: date | None
    scheduled_quantity: Decimal
    actual_quantity: Decimal
    short_imbalance_price: Decimal
    long_imbalance_price: Decimal | None = None
    tolerance_quantity: Decimal = Decimal("0")
    determination_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        sq = _exact_decimal(self.scheduled_quantity, "scheduled_quantity")
        aq = _exact_decimal(self.actual_quantity, "actual_quantity")
        tol = _exact_decimal(self.tolerance_quantity, "tolerance_quantity")
        if sq < Decimal("0") or aq < Decimal("0") or tol < Decimal("0"):
            raise ValueError("scheduled_quantity, actual_quantity, and tolerance_quantity must be >= 0")
        object.__setattr__(self, "scheduled_quantity", sq)
        object.__setattr__(self, "actual_quantity", aq)
        object.__setattr__(self, "tolerance_quantity", tol)
        object.__setattr__(
            self, "short_imbalance_price", _exact_decimal(self.short_imbalance_price, "short_imbalance_price")
        )
        if self.long_imbalance_price is not None:
            object.__setattr__(
                self, "long_imbalance_price", _exact_decimal(self.long_imbalance_price, "long_imbalance_price")
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class ImbalanceChargeResult:
    """Signed imbalance quantity (``actual - scheduled``), billable imbalance, and resulting cashflow."""

    raw_imbalance_quantity: Decimal
    billable_imbalance_quantity: Decimal
    applicable_price: Decimal
    cashflow: CashFlow


def build_imbalance_charge_cashflow(
    spec: ImbalanceChargeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> ImbalanceChargeResult:
    """Compute gas/power balancing cash-out.

    - Negative imbalance (``actual < scheduled``, short): BRP/shipper pays system operator at ``short_imbalance_price``.
    - Positive imbalance (``actual > scheduled``, long): system operator pays BRP/shipper at ``long_imbalance_price``
      (defaults to ``short_imbalance_price`` for single-price markets; negative long prices reverse direction!).
    """
    if not isinstance(spec, ImbalanceChargeSpec):
        raise TypeError(f"Expected ImbalanceChargeSpec, got {type(spec).__name__}")

    raw_imb = spec.actual_quantity - spec.scheduled_quantity
    if abs(raw_imb) <= spec.tolerance_quantity:
        billable = Decimal("0")
        price = spec.short_imbalance_price
        signed_brp_to_so = Decimal("0")
    elif raw_imb < Decimal("0"):
        # Short: BRP pays SO (positive in brp->so convention)
        billable = raw_imb + spec.tolerance_quantity  # negative
        price = spec.short_imbalance_price
        signed_brp_to_so = (-billable) * price
    else:
        # Long: SO pays BRP (negative in brp->so convention; reverses if long_imbalance_price < 0!)
        billable = raw_imb - spec.tolerance_quantity  # positive
        price = spec.long_imbalance_price if spec.long_imbalance_price is not None else spec.short_imbalance_price
        signed_brp_to_so = -(billable * price)

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "raw_imbalance_quantity": str(raw_imb),
            "billable_imbalance_quantity": str(billable),
            "applicable_imbalance_price": str(price),
        },
    )
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.shipper_or_brp,
            receiver=spec.system_operator,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            fixed_amount=signed_brp_to_so,
            cashflow_type=CashFlowType.IMBALANCE_CHARGE,
            economic_purpose=EconomicPurpose.COMPENSATION,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.shipper_or_brp,
    )
    return ImbalanceChargeResult(
        raw_imbalance_quantity=raw_imb,
        billable_imbalance_quantity=billable,
        applicable_price=price,
        cashflow=cf,
    )
