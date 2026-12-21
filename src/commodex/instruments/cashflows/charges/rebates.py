"""Conditional and retrospective commercial, volume, liquidity, and fee rebates."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import (
    AmountPrecisionPolicy,
    AmountProvenance,
    AnyCashFlowAmount,
    ConditionalAmount,
    KnownAmount,
    UnresolvedAmount,
    ZeroAmount,
)
from ..base import CashFlow
from ..components import CashFlowComponent
from ..direction import direction_for_party
from ..enums import (
    CashFlowComponentKind,
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    NettingEligibility,
    SettlementMethod,
)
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
from ..references import PartyReference
from .fees import ChargeCalculationRule, ChargeEvaluation, _enrich_metadata, evaluate_charge_rule

__all__ = (
    "RebateKind",
    "RebateConditionStatus",
    "RebateSpec",
    "RebateOutcome",
    "build_rebate_cashflow",
)

_ZERO = Decimal("0")


class RebateKind(StrEnum):
    """Category of conditional or retrospective payment reduction / rebate."""

    VOLUME_RETROSPECTIVE = "volume_retrospective"
    CONDITIONAL_PERFORMANCE = "conditional_performance"
    FEE_REBATE = "fee_rebate"
    MAKER_LIQUIDITY_REBATE = "maker_liquidity_rebate"
    LOYALTY_REBATE = "loyalty_rebate"
    SUSTAINABILITY_REBATE = "sustainability_rebate"
    COMMERCIAL_REBATE = "commercial_rebate"


class RebateConditionStatus(StrEnum):
    """Resolution status of a rebate's contractual qualifying condition."""

    SATISFIED = "satisfied"
    NOT_SATISFIED = "not_satisfied"
    PENDING = "pending"


@dataclass(frozen=True, slots=True, kw_only=True)
class RebateSpec:
    """Specification for a conditional or retrospective rebate cashflow."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    grantor: PartyReference
    beneficiary: PartyReference
    payment_date: date | None
    kind: RebateKind
    rule: ChargeCalculationRule
    basis_value: Decimal | None = None
    condition_status: RebateConditionStatus = RebateConditionStatus.SATISFIED
    condition_expression: str | None = None
    retrospective_period_start: date | None = None
    retrospective_period_end: date | None = None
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
        k = self.kind if isinstance(self.kind, RebateKind) else RebateKind(str(self.kind))
        cs = (
            self.condition_status
            if isinstance(self.condition_status, RebateConditionStatus)
            else RebateConditionStatus(str(self.condition_status))
        )
        if (
            self.retrospective_period_start is not None
            and self.retrospective_period_end is not None
            and self.retrospective_period_end < self.retrospective_period_start
        ):
            raise ValueError("retrospective_period_end cannot precede retrospective_period_start")
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "condition_status", cs)


@dataclass(frozen=True, slots=True, kw_only=True)
class RebateOutcome:
    """Result of evaluating a :class:`RebateSpec`, preserving condition status and rebate cashflow."""

    resolved: bool
    condition_status: RebateConditionStatus
    evaluation: ChargeEvaluation
    rebate_amount: Decimal | None
    cashflow: CashFlow


def build_rebate_cashflow(
    spec: RebateSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> RebateOutcome:
    """Evaluate a conditional or retrospective rebate and emit a `CashFlowType.REBATE` cashflow."""
    if not isinstance(spec, RebateSpec):
        raise TypeError(f"Expected RebateSpec, got {type(spec).__name__}")

    curr = spec.currency if isinstance(spec.currency, CurrencyCode) else CurrencyCode(spec.currency)
    perspective = perspective_party if perspective_party is not None else spec.beneficiary
    direction = direction_for_party(perspective, payer=spec.grantor, receiver=spec.beneficiary)
    evaluation = evaluate_charge_rule(spec.rule, spec.basis_value)

    attrs = {
        **dict(spec.metadata.attributes),
        "rebate_kind": spec.kind.value,
        "rebate_condition_status": spec.condition_status.value,
        "charge_basis": spec.rule.basis.value,
        "charge_rate_kind": spec.rule.rate_kind.value,
    }
    if spec.condition_expression is not None:
        attrs["rebate_condition_expression"] = spec.condition_expression

    def _make_meta(extra: dict[str, object]) -> CashFlowMetadata:
        return _enrich_metadata(
            spec.metadata,
            attributes=extra,
            settlement_method=spec.settlement_method,
            netting_eligibility=spec.netting_eligibility,
            trade_id=spec.trade_id,
            contract_id=spec.contract_id,
            agreement_id=spec.agreement_id,
            commodity_id=spec.commodity_id,
            venue_id=spec.venue_id,
        )

    if spec.condition_status is RebateConditionStatus.PENDING:
        if_true: AnyCashFlowAmount | None = None
        if evaluation.resolved and evaluation.final_amount is not None:
            if_true = (
                ZeroAmount(currency=curr)
                if evaluation.final_amount == _ZERO
                else KnownAmount(value=evaluation.final_amount, currency=curr)
            )
        cond_amt = ConditionalAmount(
            currency=curr,
            condition_expression=spec.condition_expression or f"rebate_condition({spec.kind.value})",
            if_true_amount=if_true,
            if_false_amount=ZeroAmount(currency=curr),
            outstanding_inputs=("rebate_condition",),
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.REBATE,
            economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
            amount=cond_amt,
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            accrual_start=spec.retrospective_period_start,
            accrual_end=spec.retrospective_period_end,
            status=CashFlowStatus.UNRESOLVED,
            payer=spec.grantor,
            receiver=spec.beneficiary,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return RebateOutcome(
            resolved=False,
            condition_status=spec.condition_status,
            evaluation=evaluation,
            rebate_amount=None,
            cashflow=cf,
        )

    if spec.condition_status is RebateConditionStatus.NOT_SATISFIED:
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.REBATE,
            economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
            amount=ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance),
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            accrual_start=spec.retrospective_period_start,
            accrual_end=spec.retrospective_period_end,
            status=CashFlowStatus.CONFIRMED,
            payer=spec.grantor,
            receiver=spec.beneficiary,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return RebateOutcome(
            resolved=True,
            condition_status=spec.condition_status,
            evaluation=evaluation,
            rebate_amount=_ZERO,
            cashflow=cf,
        )

    if not evaluation.resolved or evaluation.final_amount is None:
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.REBATE,
            economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
            amount=UnresolvedAmount(
                currency=curr,
                outstanding_inputs=(spec.rule.basis.value,),
                unresolved_reason=evaluation.unresolved_reason or "Missing required rebate basis value",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            ),
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            accrual_start=spec.retrospective_period_start,
            accrual_end=spec.retrospective_period_end,
            status=CashFlowStatus.UNRESOLVED,
            payer=spec.grantor,
            receiver=spec.beneficiary,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return RebateOutcome(
            resolved=False,
            condition_status=spec.condition_status,
            evaluation=evaluation,
            rebate_amount=None,
            cashflow=cf,
        )

    rebate_amt = evaluation.final_amount
    amt_obj: AnyCashFlowAmount = (
        ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance)
        if rebate_amt == _ZERO
        else KnownAmount(
            value=rebate_amt,
            currency=curr,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
    )
    rebate_attrs: dict[str, str] = {}
    if evaluation.basis_value is not None:
        rebate_attrs["basis_value"] = str(evaluation.basis_value)
    if spec.rule.rate != _ZERO:
        rebate_attrs["rate"] = str(spec.rule.rate)
    components = tuple(
        CashFlowComponent(
            component_id=f"rebate-tier-{alloc.tier_index}",
            kind=CashFlowComponentKind.REBATE,
            amount=alloc.amount,
            currency=curr,
            direction=direction,
            description=alloc.label or f"Rebate tier {alloc.tier_index}",
            attributes={"quantity": str(alloc.applicable_quantity), "rate": str(alloc.rate)},
        )
        for alloc in evaluation.tier_allocations
    ) or (
        CashFlowComponent(
            component_id=f"rebate-{spec.kind.value}",
            kind=CashFlowComponentKind.REBATE,
            amount=rebate_amt,
            currency=curr,
            direction=direction,
            description=f"{spec.kind.value} rebate",
            attributes=rebate_attrs,
        ),
    )

    cf = CashFlow(
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=CashFlowType.REBATE,
        economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
        amount=amt_obj,
        currency=curr,
        direction=direction,
        payment_date=spec.payment_date,
        determination_date=spec.determination_date,
        accrual_start=spec.retrospective_period_start,
        accrual_end=spec.retrospective_period_end,
        status=CashFlowStatus.CONFIRMED,
        payer=spec.grantor,
        receiver=spec.beneficiary,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        components=components,
        metadata=_make_meta(attrs),
    )
    return RebateOutcome(
        resolved=True,
        condition_status=spec.condition_status,
        evaluation=evaluation,
        rebate_amount=rebate_amt,
        cashflow=cf,
    )
