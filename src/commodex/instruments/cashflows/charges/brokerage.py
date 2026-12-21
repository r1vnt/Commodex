"""Agency, interdealer, executing, clearing, physical-commodity, and shipbroker brokerage charges."""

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
    VenueId,
)
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .fees import (
    ChargeCalculationBasis,
    ChargeCalculationRule,
    ChargeRateKind,
    FeeOutcome,
    FeeSpec,
    build_fee_cashflow,
    evaluate_charge_rule,
)

__all__ = (
    "BrokerageRole",
    "BrokerSplitAllocation",
    "BrokerageSpec",
    "build_brokerage_cashflow",
    "build_split_brokerage_cashflows",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class BrokerageRole(StrEnum):
    """Commercial role performed by an intermediary broker or agent."""

    EXECUTING_BROKER = "executing_broker"
    CLEARING_BROKER = "clearing_broker"
    INTERDEALER_BROKER = "interdealer_broker"
    PHYSICAL_AGENT = "physical_agent"
    SHIPBROKER = "shipbroker"
    INTRODUCING_BROKER = "introducing_broker"


@dataclass(frozen=True, slots=True, kw_only=True)
class BrokerSplitAllocation:
    """Explicit share of total brokerage allocated to one co-broker (shares must sum to 1)."""

    broker: PartyReference
    share: Decimal
    role: BrokerageRole = BrokerageRole.EXECUTING_BROKER
    cashflow_id_suffix: str | None = None

    def __post_init__(self) -> None:
        s = _exact_decimal(self.share, "BrokerSplitAllocation.share")
        if s <= _ZERO or s > _ONE:
            raise ValueError(f"BrokerSplitAllocation.share must be in (0, 1], got {s}")
        r = self.role if isinstance(self.role, BrokerageRole) else BrokerageRole(str(self.role))
        object.__setattr__(self, "share", s)
        object.__setattr__(self, "role", r)


@dataclass(frozen=True, slots=True, kw_only=True)
class BrokerageSpec:
    """Contractual agency or brokerage charge specification."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    principal: PartyReference
    broker: PartyReference
    payment_date: date | None
    rule: ChargeCalculationRule
    basis_value: Decimal | None = None
    role: BrokerageRole = BrokerageRole.EXECUTING_BROKER
    determination_date: date | None = None
    trade_id: TradeId | str | None = None
    contract_id: ContractId | str | None = None
    agreement_id: AgreementId | str | None = None
    commodity_id: CommodityId | str | None = None
    venue_id: VenueId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    settlement_method: SettlementMethod | None = None
    netting_eligibility: NettingEligibility = NettingEligibility.ELIGIBLE
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        r = self.role if isinstance(self.role, BrokerageRole) else BrokerageRole(str(self.role))
        object.__setattr__(self, "role", r)


def build_brokerage_cashflow(
    spec: BrokerageSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> FeeOutcome:
    """Evaluate a :class:`BrokerageSpec` and emit a `CashFlowType.BROKERAGE` cashflow."""
    if not isinstance(spec, BrokerageSpec):
        raise TypeError(f"Expected BrokerageSpec, got {type(spec).__name__}")

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "brokerage_role": spec.role.value,
        },
    )
    return build_fee_cashflow(
        FeeSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.principal,
            receiver=spec.broker,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            rule=spec.rule,
            basis_value=spec.basis_value,
            cashflow_type=CashFlowType.BROKERAGE,
            economic_purpose=EconomicPurpose.SERVICE_CHARGE,
            component_kind=CashFlowComponentKind.COMMISSION,
            settlement_method=spec.settlement_method,
            netting_eligibility=spec.netting_eligibility,
            trade_id=spec.trade_id,
            contract_id=spec.contract_id,
            agreement_id=spec.agreement_id,
            commodity_id=spec.commodity_id,
            venue_id=spec.venue_id,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.principal,
    )


def build_split_brokerage_cashflows(
    spec: BrokerageSpec,
    allocations: tuple[BrokerSplitAllocation, ...],
    *,
    perspective_party: PartyReference | str | None = None,
) -> tuple[FeeOutcome, ...]:
    """Allocate a total brokerage charge across multiple co-brokers whose shares sum exactly to 1."""
    if not isinstance(spec, BrokerageSpec):
        raise TypeError(f"Expected BrokerageSpec, got {type(spec).__name__}")
    if not allocations:
        raise ValueError("allocations must contain at least one BrokerSplitAllocation")
    total_share = sum((a.share for a in allocations), _ZERO)
    if total_share != _ONE:
        raise ValueError(f"BrokerSplitAllocation shares must sum exactly to 1, got {total_share}")

    base_eval = evaluate_charge_rule(spec.rule, spec.basis_value)
    base_id = str(spec.cashflow_id)
    outcomes: list[FeeOutcome] = []
    for idx, alloc in enumerate(allocations):
        suffix = alloc.cashflow_id_suffix or f"split-{idx + 1}"
        if not base_eval.resolved or base_eval.final_amount is None:
            sub_rule = spec.rule
            sub_basis = None
        else:
            sub_rule = ChargeCalculationRule(
                basis=ChargeCalculationBasis.FIXED_AMOUNT,
                rate_kind=ChargeRateKind.FIXED,
                fixed_amount=base_eval.final_amount * alloc.share,
            )
            sub_basis = None
        sub_meta = replace(
            spec.metadata,
            attributes={
                **dict(spec.metadata.attributes),
                "brokerage_split_share": str(alloc.share),
                "original_charge_basis": spec.rule.basis.value,
            },
        )
        outcomes.append(
            build_brokerage_cashflow(
                BrokerageSpec(
                    cashflow_id=f"{base_id}-{suffix}",
                    instrument_id=spec.instrument_id,
                    currency=spec.currency,
                    principal=spec.principal,
                    broker=alloc.broker,
                    payment_date=spec.payment_date,
                    determination_date=spec.determination_date,
                    rule=sub_rule,
                    basis_value=sub_basis,
                    role=alloc.role,
                    trade_id=spec.trade_id,
                    contract_id=spec.contract_id,
                    agreement_id=spec.agreement_id,
                    commodity_id=spec.commodity_id,
                    venue_id=spec.venue_id,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    settlement_method=spec.settlement_method,
                    netting_eligibility=spec.netting_eligibility,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=sub_meta,
                ),
                perspective_party=perspective_party if perspective_party is not None else spec.principal,
            )
        )
    return tuple(outcomes)
