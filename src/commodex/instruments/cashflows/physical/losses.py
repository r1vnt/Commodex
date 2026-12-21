"""Physical commodity loss cashflows (shrinkage, evaporation, boil-off, and handling losses)."""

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
    "PhysicalLossKind",
    "LossChargeSpec",
    "LossChargeResult",
    "build_loss_charge_cashflow",
)


class PhysicalLossKind(StrEnum):
    """Category of physical volume loss during storage, transit, or handling."""

    SHRINKAGE = "shrinkage"
    EVAPORATION = "evaporation"
    BOIL_OFF = "boil_off"
    HANDLING_LOSS = "handling_loss"
    TRANSIT_LOSS = "transit_loss"


@dataclass(frozen=True, slots=True, kw_only=True)
class LossChargeSpec:
    """Excess physical loss compensation beyond contractual franchise/allowance threshold."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    liable_party: PartyReference
    claimant: PartyReference
    payment_date: date | None
    kind: PhysicalLossKind
    reference_quantity: Decimal
    observed_loss_quantity: Decimal
    allowance_fraction: Decimal = Decimal("0")
    allowance_quantity: Decimal = Decimal("0")
    valuation_unit_price: Decimal
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, PhysicalLossKind) else PhysicalLossKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        for attr in ("reference_quantity", "observed_loss_quantity", "allowance_fraction", "allowance_quantity", "valuation_unit_price"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)


@dataclass(frozen=True, slots=True, kw_only=True)
class LossChargeResult:
    """Breakdown of permitted loss allowance, chargeable excess loss, and compensation cashflow."""

    permitted_allowance_quantity: Decimal
    chargeable_excess_loss: Decimal
    cashflow: CashFlow


def build_loss_charge_cashflow(
    spec: LossChargeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> LossChargeResult:
    """Compute excess physical loss compensation above permitted shrinkage/boil-off allowance."""
    if not isinstance(spec, LossChargeSpec):
        raise TypeError(f"Expected LossChargeSpec, got {type(spec).__name__}")
    permitted = spec.allowance_quantity + (spec.reference_quantity * spec.allowance_fraction)
    excess = max(spec.observed_loss_quantity - permitted, Decimal("0"))
    amount = excess * spec.valuation_unit_price

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "loss_kind": spec.kind.value,
            "permitted_allowance_quantity": str(permitted),
            "chargeable_excess_loss": str(excess),
        },
    )
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.liable_party,
            receiver=spec.claimant,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_amount=amount,
            cashflow_type=CashFlowType.DAMAGES if excess > Decimal("0") else CashFlowType.ADJUSTMENT,
            economic_purpose=EconomicPurpose.COMPENSATION,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.liable_party,
    )
    return LossChargeResult(
        permitted_allowance_quantity=permitted,
        chargeable_excess_loss=excess,
        cashflow=cf,
    )
