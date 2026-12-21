"""Clearing-house transaction, settlement, exercise, delivery, and maintenance fees."""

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
    ClearingHouseId,
    CommodityId,
    ContractId,
    CurrencyCode,
    InstrumentId,
    LegId,
    ObligationId,
    TradeId,
    VenueId,
)
from ..metadata import CashFlowMetadata
from ..references import PartyReference
from .fees import ChargeCalculationRule, FeeOutcome, FeeSpec, build_fee_cashflow

__all__ = (
    "ClearingFeeKind",
    "ClearingFeeSpec",
    "build_clearing_fee_cashflow",
)


class ClearingFeeKind(StrEnum):
    """Classification of clearing-house related transaction and settlement fees."""

    TRANSACTION = "transaction"
    SETTLEMENT = "settlement"
    EXERCISE_AND_ASSIGNMENT = "exercise_and_assignment"
    DELIVERY_CLEARING = "delivery_clearing"
    POSITION_MAINTENANCE = "position_maintenance"
    GIVE_UP = "give_up"
    RISK_MANAGEMENT = "risk_management"


@dataclass(frozen=True, slots=True, kw_only=True)
class ClearingFeeSpec:
    """User-configured clearing fee rule evaluated against contract count, quantity, notional, or volume."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    clearing_member: PartyReference
    clearing_house: PartyReference
    clearing_house_id: ClearingHouseId | str
    payment_date: date | None
    kind: ClearingFeeKind
    rule: ChargeCalculationRule
    basis_value: Decimal | None = None
    venue_id: VenueId | str | None = None
    determination_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    trade_id: TradeId | str | None = None
    contract_id: ContractId | str | None = None
    agreement_id: AgreementId | str | None = None
    commodity_id: CommodityId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    settlement_method: SettlementMethod = SettlementMethod.CLEARING_HOUSE
    netting_eligibility: NettingEligibility = NettingEligibility.ELIGIBLE
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, ClearingFeeKind) else ClearingFeeKind(str(self.kind))
        ch = (
            self.clearing_house_id
            if isinstance(self.clearing_house_id, ClearingHouseId)
            else ClearingHouseId(self.clearing_house_id)
        )
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "clearing_house_id", ch)


def build_clearing_fee_cashflow(
    spec: ClearingFeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> FeeOutcome:
    """Evaluate a :class:`ClearingFeeSpec` and emit a `CashFlowType.CLEARING_FEE` cashflow."""
    if not isinstance(spec, ClearingFeeSpec):
        raise TypeError(f"Expected ClearingFeeSpec, got {type(spec).__name__}")

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "clearing_fee_kind": spec.kind.value,
        },
    )
    return build_fee_cashflow(
        FeeSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.clearing_member,
            receiver=spec.clearing_house,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            rule=spec.rule,
            basis_value=spec.basis_value,
            cashflow_type=CashFlowType.CLEARING_FEE,
            economic_purpose=EconomicPurpose.SERVICE_CHARGE,
            component_kind=CashFlowComponentKind.FEE,
            settlement_method=spec.settlement_method,
            netting_eligibility=spec.netting_eligibility,
            trade_id=spec.trade_id,
            contract_id=spec.contract_id,
            agreement_id=spec.agreement_id,
            commodity_id=spec.commodity_id,
            venue_id=spec.venue_id,
            clearing_house_id=spec.clearing_house_id,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.clearing_member,
    )
