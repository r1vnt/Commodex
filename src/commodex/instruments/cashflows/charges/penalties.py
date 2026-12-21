"""Contractually determined penalties and liquidated damages cashflows."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..enums import CashFlowComponentKind, CashFlowType, EconomicPurpose, NettingEligibility, SettlementMethod
from ..identifiers import (
    AgreementId,
    CashFlowId,
    CommodityId,
    ContractId,
    CurrencyCode,
    InstrumentId,
    LegId,
    ObligationId,
    TradeId,
)
from ..metadata import CashFlowMetadata
from ..references import PartyReference
from .fees import ChargeCalculationRule, FeeOutcome, FeeSpec, build_fee_cashflow

__all__ = (
    "PenaltyKind",
    "PenaltySpec",
    "build_penalty_cashflow",
)


class PenaltyKind(StrEnum):
    """Contractually specified penalty or liquidated-damages category."""

    CONTRACTUAL_PENALTY = "contractual_penalty"
    LIQUIDATED_DAMAGES = "liquidated_damages"
    DELIVERY_SHORTFALL = "delivery_shortfall"
    QUALITY_BREACH = "quality_breach"
    NOMINATION_BREACH = "nomination_breach"
    AVAILABILITY_BREACH = "availability_breach"
    REGULATORY_COMPLIANCE_PENALTY = "regulatory_compliance_penalty"


@dataclass(frozen=True, slots=True, kw_only=True)
class PenaltySpec:
    """Contractual penalty or liquidated damages specification evaluated via a :class:`ChargeCalculationRule`."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    obligor: PartyReference
    beneficiary: PartyReference
    payment_date: date | None
    kind: PenaltyKind
    rule: ChargeCalculationRule
    basis_value: Decimal | None = None
    breach_reference: str | None = None
    determination_date: date | None = None
    trade_id: TradeId | str | None = None
    contract_id: ContractId | str | None = None
    agreement_id: AgreementId | str | None = None
    commodity_id: CommodityId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    settlement_method: SettlementMethod | None = None
    netting_eligibility: NettingEligibility = NettingEligibility.ELIGIBLE
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, PenaltyKind) else PenaltyKind(str(self.kind))
        object.__setattr__(self, "kind", k)


def build_penalty_cashflow(
    spec: PenaltySpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> FeeOutcome:
    """Evaluate a :class:`PenaltySpec` and emit a `PENALTY` or `DAMAGES` cashflow."""
    if not isinstance(spec, PenaltySpec):
        raise TypeError(f"Expected PenaltySpec, got {type(spec).__name__}")

    cf_type = (
        CashFlowType.DAMAGES
        if spec.kind is PenaltyKind.LIQUIDATED_DAMAGES
        else CashFlowType.PENALTY
    )
    attrs = {
        **dict(spec.metadata.attributes),
        "penalty_kind": spec.kind.value,
    }
    if spec.breach_reference is not None:
        attrs["breach_reference"] = spec.breach_reference

    meta = replace(spec.metadata, attributes=attrs)
    return build_fee_cashflow(
        FeeSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.obligor,
            receiver=spec.beneficiary,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            rule=spec.rule,
            basis_value=spec.basis_value,
            cashflow_type=cf_type,
            economic_purpose=EconomicPurpose.COMPENSATION,
            component_kind=CashFlowComponentKind.PENALTY,
            settlement_method=spec.settlement_method,
            netting_eligibility=spec.netting_eligibility,
            trade_id=spec.trade_id,
            contract_id=spec.contract_id,
            agreement_id=spec.agreement_id,
            commodity_id=spec.commodity_id,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.obligor,
    )
