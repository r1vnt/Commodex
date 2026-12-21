"""Conditional offset and environmental certificate issuance payments gated on registry verification."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance, ConditionalAmount, KnownAmount, ZeroAmount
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
from .allowance_payments import RegistryActionKind, RegistryObligationRecord

__all__ = (
    "IssuanceVerificationStatus",
    "ConditionalIssuanceSpec",
    "IssuancePaymentResult",
    "build_issuance_payment",
)


class IssuanceVerificationStatus(StrEnum):
    """Registry verification and issuance status gating a conditional issuance payment."""

    PENDING_VERIFICATION = "pending_verification"
    VERIFIED_AND_ISSUED = "verified_and_issued"
    PARTIALLY_ISSUED = "partially_issued"
    REJECTED_OR_FAILED = "rejected_or_failed"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConditionalIssuanceSpec:
    """Payment conditional upon verified issuance of carbon offsets or renewable certificates."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    project_developer: PartyReference
    expected_quantity: Decimal
    unit_price: Decimal
    instrument_kind: str = "carbon_offset"
    unit: str = "tCO2e"
    registry_name: str | None = None
    vintage: str | None = None
    payment_date: date | None = None
    leg_id: LegId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        eq = _exact_decimal(self.expected_quantity, "expected_quantity")
        if eq <= Decimal("0"):
            raise ValueError("expected_quantity must be > 0")
        object.__setattr__(self, "expected_quantity", eq)
        object.__setattr__(self, "unit_price", _exact_decimal(self.unit_price, "unit_price"))


@dataclass(frozen=True, slots=True, kw_only=True)
class IssuancePaymentResult:
    """Monetary issuance payment (or conditional/zero outcome) paired with separate non-monetary issuance record."""

    cashflow: CashFlow
    issued_quantity: Decimal | None
    registry_obligation: RegistryObligationRecord | None = None


def build_issuance_payment(
    spec: ConditionalIssuanceSpec,
    *,
    verification_status: IssuanceVerificationStatus = IssuanceVerificationStatus.PENDING_VERIFICATION,
    verified_issued_quantity: Decimal | None = None,
    issuance_date: date | None = None,
    payment_date: date | None = None,
    perspective_party: PartyReference | str | None = None,
) -> IssuancePaymentResult:
    """Resolve conditional offset/certificate issuance payment across verification outcomes."""
    if not isinstance(spec, ConditionalIssuanceSpec):
        raise TypeError(f"Expected ConditionalIssuanceSpec, got {type(spec).__name__}")
    vst = (
        verification_status
        if isinstance(verification_status, IssuanceVerificationStatus)
        else IssuanceVerificationStatus(str(verification_status))
    )
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.buyer
    persp_id = persp.party_id if isinstance(persp, PartyReference) else str(persp)
    nom_dir = CashFlowDirection.PAY if persp_id == spec.buyer.party_id else CashFlowDirection.RECEIVE
    eff_pay_date = payment_date if payment_date is not None else spec.payment_date

    if vst is IssuanceVerificationStatus.PENDING_VERIFICATION:
        cond = ConditionalAmount(
            currency=ccy,
            condition_expression=f"registry_issuance_verified({spec.instrument_kind})",
            if_true_amount=KnownAmount(value=abs(spec.expected_quantity * spec.unit_price), currency=ccy),
            if_false_amount=ZeroAmount(currency=ccy, reason="issuance_not_verified"),
            outstanding_inputs=("REGISTRY_ISSUANCE_VERIFICATION",),
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        cf = CashFlow(
            cashflow_id=CashFlowId(str(spec.cashflow_id)),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=CashFlowType.ISSUANCE_PAYMENT,
            amount=cond,
            currency=ccy,
            direction=nom_dir,
            payment_date=eff_pay_date,
            payer=spec.buyer,
            receiver=spec.project_developer,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(
                calculation_status=CalculationStatus.UNRESOLVED,
                obligation_status=ObligationStatus.CONDITIONAL,
            ),
            metadata=spec.metadata,
        )
        return IssuancePaymentResult(cashflow=cf, issued_quantity=None, registry_obligation=None)

    if vst is IssuanceVerificationStatus.REJECTED_OR_FAILED:
        cf = CashFlow(
            cashflow_id=CashFlowId(str(spec.cashflow_id)),
            instrument_id=InstrumentId(str(spec.instrument_id)),
            cashflow_type=CashFlowType.ISSUANCE_PAYMENT,
            amount=ZeroAmount(
                currency=ccy,
                reason="issuance_verification_rejected",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            ),
            currency=ccy,
            direction=CashFlowDirection.NEUTRAL,
            payment_date=eff_pay_date,
            determination_date=issuance_date,
            payer=spec.buyer,
            receiver=spec.project_developer,
            leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
            economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
            status=CashFlowStatus.CONFIRMED,
            state=CashFlowState(
                calculation_status=CalculationStatus.DETERMINED,
                obligation_status=ObligationStatus.EXTINGUISHED,
            ),
            metadata=spec.metadata,
        )
        return IssuancePaymentResult(cashflow=cf, issued_quantity=Decimal("0"), registry_obligation=None)

    issued_qty = (
        _exact_decimal(verified_issued_quantity, "verified_issued_quantity")
        if verified_issued_quantity is not None
        else spec.expected_quantity
    )
    if issued_qty < Decimal("0"):
        raise ValueError("verified_issued_quantity must be >= 0")

    reg_obl = (
        RegistryObligationRecord(
            obligation_id=ObligationId(f"ISS-{spec.cashflow_id}"),
            action=RegistryActionKind.ISSUANCE,
            instrument_kind=spec.instrument_kind,
            quantity=issued_qty,
            unit=spec.unit,
            registry_name=spec.registry_name,
            vintage=spec.vintage,
            due_date=issuance_date or eff_pay_date,
        )
        if issued_qty > Decimal("0")
        else None
    )
    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "verification_status": vst.value,
            "issued_quantity": str(issued_qty),
        },
    )
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=ccy,
            payer=spec.buyer,
            receiver=spec.project_developer,
            payment_date=eff_pay_date,
            determination_date=issuance_date,
            fixed_price=spec.unit_price,
            quantity=issued_qty,
            cashflow_type=CashFlowType.ISSUANCE_PAYMENT,
            economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
            leg_id=spec.leg_id,
            obligation_id=reg_obl.obligation_id if reg_obl is not None else None,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=persp,
    )
    return IssuancePaymentResult(cashflow=cf, issued_quantity=issued_qty, registry_obligation=reg_obl)
