"""Sustainability-linked payments: emissions incentives, rebates, carbon-intensity adjustments, and verification-gated flows."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance, ConditionalAmount, ZeroAmount
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import (
    CalculationStatus,
    CashFlowDirection,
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
    "SustainabilityPaymentKind",
    "VerificationState",
    "SustainabilityPerformanceSpec",
    "build_performance_payment",
)


class SustainabilityPaymentKind(StrEnum):
    """Sustainability-linked monetary adjustment or incentive mechanism."""

    EMISSIONS_REDUCTION_INCENTIVE = "emissions_reduction_incentive"
    PERFORMANCE_REBATE = "performance_rebate"
    CARBON_INTENSITY_ADJUSTMENT = "carbon_intensity_adjustment"
    SUSTAINABILITY_PREMIUM = "sustainability_premium"
    VERIFICATION_DEPENDENT_PAYMENT = "verification_dependent_payment"


class VerificationState(StrEnum):
    """Third-party verification state for a sustainability-linked payment."""

    PENDING = "pending"
    VERIFIED = "verified"
    FAILED = "failed"


@dataclass(frozen=True, slots=True, kw_only=True)
class SustainabilityPerformanceSpec:
    """Sustainability-linked incentive, rebate, carbon-intensity adjustment, or verification-gated payment."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    nominal_payer: PartyReference
    nominal_receiver: PartyReference
    payment_date: date | None
    kind: SustainabilityPaymentKind
    quantity: Decimal = Decimal("1")
    unit_rate: Decimal = Decimal("0")
    target_carbon_intensity: Decimal | None = None
    actual_carbon_intensity: Decimal | None = None
    verified_reduction_tonnes: Decimal | None = None
    fixed_incentive_or_penalty: Decimal | None = None
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = (
            self.kind
            if isinstance(self.kind, SustainabilityPaymentKind)
            else SustainabilityPaymentKind(str(self.kind))
        )
        object.__setattr__(self, "kind", k)
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "unit_rate", _exact_decimal(self.unit_rate, "unit_rate"))
        for attr in ("target_carbon_intensity", "actual_carbon_intensity", "verified_reduction_tonnes", "fixed_incentive_or_penalty"):
            raw = getattr(self, attr)
            if raw is not None:
                object.__setattr__(self, attr, _exact_decimal(raw, attr))


def build_performance_payment(
    spec: SustainabilityPerformanceSpec,
    *,
    verification_state: VerificationState = VerificationState.VERIFIED,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build sustainability-linked payment (pending verification preserves ``ConditionalAmount``)."""
    if not isinstance(spec, SustainabilityPerformanceSpec):
        raise TypeError(f"Expected SustainabilityPerformanceSpec, got {type(spec).__name__}")
    vst = (
        verification_state
        if isinstance(verification_state, VerificationState)
        else VerificationState(str(verification_state))
    )
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.nominal_payer
    persp_id = persp.party_id if isinstance(persp, PartyReference) else str(persp)
    nom_dir = CashFlowDirection.PAY if persp_id == spec.nominal_payer.party_id else CashFlowDirection.RECEIVE

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "sustainability_payment_kind": spec.kind.value,
            "verification_state": vst.value,
        },
    )

    if vst is VerificationState.PENDING:
        return CashFlow(
            cashflow_id=CashFlowId(str(spec.cashflow_id)),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=CashFlowType.PERFORMANCE_PAYMENT,
            amount=ConditionalAmount(
                currency=ccy,
                condition_expression=f"sustainability_verified({spec.kind.value})",
                if_false_amount=ZeroAmount(currency=ccy, reason="verification_failed"),
                outstanding_inputs=("THIRD_PARTY_VERIFICATION",),
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            ),
            currency=ccy,
            direction=nom_dir,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            payer=spec.nominal_payer,
            receiver=spec.nominal_receiver,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
            economic_purpose=EconomicPurpose.COMPENSATION,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(
                calculation_status=CalculationStatus.UNRESOLVED,
                obligation_status=ObligationStatus.CONDITIONAL,
            ),
            metadata=meta,
        )

    if vst is VerificationState.FAILED:
        return CashFlow(
            cashflow_id=CashFlowId(str(spec.cashflow_id)),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=CashFlowType.PERFORMANCE_PAYMENT,
            amount=ZeroAmount(
                currency=ccy,
                reason="sustainability_verification_failed",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            ),
            currency=ccy,
            direction=CashFlowDirection.NEUTRAL,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            payer=spec.nominal_payer,
            receiver=spec.nominal_receiver,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
            economic_purpose=EconomicPurpose.COMPENSATION,
            status=CashFlowStatus.CONFIRMED,
            state=CashFlowState(
                calculation_status=CalculationStatus.DETERMINED,
                obligation_status=ObligationStatus.EXTINGUISHED,
            ),
            metadata=meta,
        )

    # VERIFIED calculation
    if spec.kind is SustainabilityPaymentKind.CARBON_INTENSITY_ADJUSTMENT:
        if spec.target_carbon_intensity is None or spec.actual_carbon_intensity is None:
            raise ValueError("CARBON_INTENSITY_ADJUSTMENT requires target_carbon_intensity and actual_carbon_intensity")
        # Cleaner than target (actual < target) -> positive bonus (nominal_payer pays nominal_receiver);
        # dirtier than target (actual > target) -> negative -> reverses payer/receiver as penalty/rebate!
        signed_amount = (spec.target_carbon_intensity - spec.actual_carbon_intensity) * spec.quantity * spec.unit_rate
        cf_type = CashFlowType.PERFORMANCE_PAYMENT
        ep = EconomicPurpose.COMPENSATION
    elif spec.kind is SustainabilityPaymentKind.EMISSIONS_REDUCTION_INCENTIVE:
        if spec.fixed_incentive_or_penalty is not None:
            signed_amount = spec.fixed_incentive_or_penalty
        elif spec.verified_reduction_tonnes is not None:
            signed_amount = spec.verified_reduction_tonnes * spec.unit_rate
        else:
            raise ValueError("EMISSIONS_REDUCTION_INCENTIVE requires verified_reduction_tonnes or fixed_incentive_or_penalty")
        cf_type = CashFlowType.PERFORMANCE_PAYMENT
        ep = EconomicPurpose.COMPENSATION
    elif spec.kind is SustainabilityPaymentKind.PERFORMANCE_REBATE:
        signed_amount = (
            spec.fixed_incentive_or_penalty
            if spec.fixed_incentive_or_penalty is not None
            else spec.quantity * spec.unit_rate
        )
        cf_type = CashFlowType.REBATE
        ep = EconomicPurpose.REFUND_OR_CORRECTION
    else:
        signed_amount = (
            spec.fixed_incentive_or_penalty
            if spec.fixed_incentive_or_penalty is not None
            else spec.quantity * spec.unit_rate
        )
        cf_type = CashFlowType.PERFORMANCE_PAYMENT
        ep = EconomicPurpose.PURCHASE_CONSIDERATION if spec.kind is SustainabilityPaymentKind.SUSTAINABILITY_PREMIUM else EconomicPurpose.COMPENSATION

    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=ccy,
            payer=spec.nominal_payer,
            receiver=spec.nominal_receiver,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_amount=signed_amount,
            cashflow_type=cf_type,
            economic_purpose=ep,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=persp,
    )
