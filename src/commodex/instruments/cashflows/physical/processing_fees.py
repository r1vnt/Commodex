"""Smelting, refining, tolling, and concentrate treatment/refining (TC/RC) processing fee cashflows."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance, KnownAmount, ZeroAmount
from ..base import CashFlow
from ..components import CashFlowComponent
from ..direction import resolve_signed_obligation
from ..enums import (
    CalculationStatus,
    CashFlowComponentKind,
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    ObligationStatus,
)
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..status import CashFlowState

__all__ = (
    "ProcessingFeeKind",
    "ProcessingFeeSpec",
    "build_processing_fee_cashflow",
)


class ProcessingFeeKind(StrEnum):
    """Physical commodity processing/conversion fee structure."""

    SMELTING_TC = "smelting_tc"
    REFINING_RC = "refining_rc"
    CONCENTRATE_TC_RC = "concentrate_tc_rc"
    TOLLING = "tolling"
    LIQUEFACTION_OR_REGAS = "liquefaction_or_regas"


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessingFeeSpec:
    """Processing/tolling/TC-RC fee specification with optional price-participation adjustment."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    customer: PartyReference
    processor: PartyReference
    payment_date: date | None
    kind: ProcessingFeeKind
    fixed_tolling_fee: Decimal = Decimal("0")
    dry_feed_quantity: Decimal = Decimal("0")
    treatment_charge_per_unit: Decimal = Decimal("0")
    payable_output_quantity: Decimal = Decimal("0")
    refining_charge_per_unit: Decimal = Decimal("0")
    price_participation_adjustment: Decimal = Decimal("0")
    accrual_start: date | None = None
    accrual_end: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, ProcessingFeeKind) else ProcessingFeeKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        for attr in ("fixed_tolling_fee", "dry_feed_quantity", "treatment_charge_per_unit", "payable_output_quantity", "refining_charge_per_unit"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)
        object.__setattr__(
            self,
            "price_participation_adjustment",
            _exact_decimal(self.price_participation_adjustment, "price_participation_adjustment"),
        )


def build_processing_fee_cashflow(
    spec: ProcessingFeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Compute decomposed smelting/refining/tolling/TC-RC processing fee cashflow."""
    if not isinstance(spec, ProcessingFeeSpec):
        raise TypeError(f"Expected ProcessingFeeSpec, got {type(spec).__name__}")
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.customer

    tc = spec.dry_feed_quantity * spec.treatment_charge_per_unit
    rc = spec.payable_output_quantity * spec.refining_charge_per_unit
    total = spec.fixed_tolling_fee + tc + rc + spec.price_participation_adjustment
    if spec.precision_policy is not None:
        sign = Decimal("-1") if total < Decimal("0") else Decimal("1")
        total = sign * spec.precision_policy.apply(abs(total))

    obl = resolve_signed_obligation(total, str(ccy), nominal_payer=spec.customer, nominal_receiver=spec.processor)

    raw_parts = [
        ("fixed_tolling", spec.fixed_tolling_fee, "Fixed tolling/processing fee"),
        ("treatment_charge", tc, "Treatment charge (TC)"),
        ("refining_charge", rc, "Refining charge (RC)"),
        ("price_participation", spec.price_participation_adjustment, "Price participation adjustment"),
    ]
    components = tuple(
        CashFlowComponent(
            component_id=cid,
            kind=CashFlowComponentKind.FEE,
            amount=abs(val),
            currency=ccy,
            direction=resolve_signed_obligation(val, str(ccy), nominal_payer=spec.customer, nominal_receiver=spec.processor).direction_for(persp),
            description=desc,
        )
        for cid, val, desc in raw_parts
        if val != Decimal("0")
    )

    if obl.magnitude == Decimal("0"):
        amt: KnownAmount | ZeroAmount = ZeroAmount(currency=ccy, reason="zero_processing_fee")
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.EXTINGUISHED,
        )
    else:
        amt = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula="C_processing = fixed_tolling + TC + RC + price_participation",
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

    meta = replace(
        spec.metadata,
        attributes={**dict(spec.metadata.attributes), "processing_fee_kind": spec.kind.value},
    )
    return CashFlow(
        cashflow_id=CashFlowId(str(spec.cashflow_id)),
        instrument_id=InstrumentId(str(spec.instrument_id)),
        cashflow_type=CashFlowType.PROCESSING_FEE,
        amount=amt,
        currency=ccy,
        direction=obl.direction_for(persp),
        payment_date=spec.payment_date,
        accrual_start=spec.accrual_start,
        accrual_end=spec.accrual_end,
        payer=obl.payer,
        receiver=obl.receiver,
        leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
        obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
        economic_purpose=EconomicPurpose.SERVICE_CHARGE,
        status=CashFlowStatus.CONFIRMED,
        state=state,
        components=components,
        metadata=meta,
    )
