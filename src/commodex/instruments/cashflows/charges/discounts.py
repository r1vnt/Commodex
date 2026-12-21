"""Early-payment, quantity/volume, and commercial discounts as credit cashflows or invoice components."""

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
    CashFlowDirection,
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
    InvoiceId,
    LegId,
    ObligationId,
    TradeId,
)
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .fees import ChargeCalculationRule, ChargeEvaluation, _enrich_metadata, evaluate_charge_rule

__all__ = (
    "DiscountKind",
    "DiscountTreatment",
    "DiscountSpec",
    "DiscountOutcome",
    "build_discount",
)

_ZERO = Decimal("0")


class DiscountKind(StrEnum):
    """Commercial or payment-timing discount category."""

    EARLY_PAYMENT = "early_payment"
    QUANTITY_VOLUME = "quantity_volume"
    COMMERCIAL = "commercial"
    PROMPT_SETTLEMENT = "prompt_settlement"
    PRICE_ALLOWANCE = "price_allowance"


class DiscountTreatment(StrEnum):
    """Whether a discount is emitted as a standalone credit cashflow or an invoice deduction component."""

    SEPARATE_CASHFLOW = "separate_cashflow"
    INVOICE_DEDUCTION = "invoice_deduction"


@dataclass(frozen=True, slots=True, kw_only=True)
class DiscountSpec:
    """Specification for an early-payment, quantity, or commercial discount."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    grantor: PartyReference
    beneficiary: PartyReference
    payment_date: date | None
    kind: DiscountKind
    rule: ChargeCalculationRule
    basis_value: Decimal | None = None
    gross_invoice_amount: Decimal | None = None
    treatment: DiscountTreatment = DiscountTreatment.SEPARATE_CASHFLOW
    early_payment_deadline: date | None = None
    actual_payment_date: date | None = None
    determination_date: date | None = None
    invoice_id: InvoiceId | str | None = None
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
        k = self.kind if isinstance(self.kind, DiscountKind) else DiscountKind(str(self.kind))
        t = self.treatment if isinstance(self.treatment, DiscountTreatment) else DiscountTreatment(str(self.treatment))
        if k is DiscountKind.EARLY_PAYMENT and self.early_payment_deadline is None:
            raise ValueError("EARLY_PAYMENT discount requires early_payment_deadline")
        gia: Decimal | None = None
        if self.gross_invoice_amount is not None:
            gia = _exact_decimal(self.gross_invoice_amount, "DiscountSpec.gross_invoice_amount")
            if gia < _ZERO:
                raise ValueError("gross_invoice_amount must be >= 0")
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "treatment", t)
        object.__setattr__(self, "gross_invoice_amount", gia)


@dataclass(frozen=True, slots=True, kw_only=True)
class DiscountOutcome:
    """Result of evaluating a :class:`DiscountSpec`."""

    resolved: bool
    eligible: bool | None
    evaluation: ChargeEvaluation
    discount_amount: Decimal | None
    net_amount_after_discount: Decimal | None
    invoice_component: CashFlowComponent | None
    cashflow: CashFlow | None


def build_discount(
    spec: DiscountSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> DiscountOutcome:
    """Evaluate a discount rule and emit a credit cashflow and/or negative invoice deduction component."""
    if not isinstance(spec, DiscountSpec):
        raise TypeError(f"Expected DiscountSpec, got {type(spec).__name__}")

    curr = spec.currency if isinstance(spec.currency, CurrencyCode) else CurrencyCode(spec.currency)
    perspective = perspective_party if perspective_party is not None else spec.beneficiary
    direction = direction_for_party(perspective, payer=spec.grantor, receiver=spec.beneficiary)
    evaluation = evaluate_charge_rule(spec.rule, spec.basis_value)

    attrs = {
        **dict(spec.metadata.attributes),
        "discount_kind": spec.kind.value,
        "discount_treatment": spec.treatment.value,
        "charge_basis": spec.rule.basis.value,
    }
    if spec.early_payment_deadline is not None:
        attrs["early_payment_deadline"] = spec.early_payment_deadline.isoformat()
    if spec.actual_payment_date is not None:
        attrs["actual_payment_date"] = spec.actual_payment_date.isoformat()

    def _make_meta(extra: dict[str, object]) -> CashFlowMetadata:
        return _enrich_metadata(
            spec.metadata,
            attributes=extra,
            settlement_method=spec.settlement_method,
            netting_eligibility=spec.netting_eligibility,
            invoice_id=spec.invoice_id,
            trade_id=spec.trade_id,
            contract_id=spec.contract_id,
            agreement_id=spec.agreement_id,
            commodity_id=spec.commodity_id,
        )

    # Early-payment eligibility gate
    if spec.kind is DiscountKind.EARLY_PAYMENT:
        assert spec.early_payment_deadline is not None
        if spec.actual_payment_date is None:
            if_true: AnyCashFlowAmount | None = None
            if evaluation.resolved and evaluation.final_amount is not None:
                if_true = (
                    ZeroAmount(currency=curr)
                    if evaluation.final_amount == _ZERO
                    else KnownAmount(value=evaluation.final_amount, currency=curr)
                )
            cond_amt = ConditionalAmount(
                currency=curr,
                condition_expression=f"actual_payment_date <= {spec.early_payment_deadline.isoformat()}",
                if_true_amount=if_true,
                if_false_amount=ZeroAmount(currency=curr),
                outstanding_inputs=("actual_payment_date",),
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
            cf = (
                CashFlow(
                    cashflow_id=spec.cashflow_id,
                    instrument_id=spec.instrument_id,
                    cashflow_type=CashFlowType.DISCOUNT,
                    economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
                    amount=cond_amt,
                    currency=curr,
                    direction=direction,
                    payment_date=spec.payment_date,
                    determination_date=spec.determination_date,
                    status=CashFlowStatus.UNRESOLVED,
                    payer=spec.grantor,
                    receiver=spec.beneficiary,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    metadata=_make_meta(attrs),
                )
                if spec.treatment is DiscountTreatment.SEPARATE_CASHFLOW
                else None
            )
            return DiscountOutcome(
                resolved=False,
                eligible=None,
                evaluation=evaluation,
                discount_amount=None,
                net_amount_after_discount=None,
                invoice_component=None,
                cashflow=cf,
            )

        if spec.actual_payment_date > spec.early_payment_deadline:
            attrs["early_payment_eligible"] = False
            cf = (
                CashFlow(
                    cashflow_id=spec.cashflow_id,
                    instrument_id=spec.instrument_id,
                    cashflow_type=CashFlowType.DISCOUNT,
                    economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
                    amount=ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance),
                    currency=curr,
                    direction=direction,
                    payment_date=spec.payment_date,
                    determination_date=spec.determination_date,
                    status=CashFlowStatus.CONFIRMED,
                    payer=spec.grantor,
                    receiver=spec.beneficiary,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    metadata=_make_meta(attrs),
                )
                if spec.treatment is DiscountTreatment.SEPARATE_CASHFLOW
                else None
            )
            return DiscountOutcome(
                resolved=True,
                eligible=False,
                evaluation=evaluation,
                discount_amount=_ZERO,
                net_amount_after_discount=spec.gross_invoice_amount,
                invoice_component=None,
                cashflow=cf,
            )
        attrs["early_payment_eligible"] = True

    if not evaluation.resolved or evaluation.final_amount is None:
        cf = (
            CashFlow(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                cashflow_type=CashFlowType.DISCOUNT,
                economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
                amount=UnresolvedAmount(
                    currency=curr,
                    outstanding_inputs=(spec.rule.basis.value,),
                    unresolved_reason=evaluation.unresolved_reason or "Missing required discount basis value",
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                ),
                currency=curr,
                direction=direction,
                payment_date=spec.payment_date,
                determination_date=spec.determination_date,
                status=CashFlowStatus.UNRESOLVED,
                payer=spec.grantor,
                receiver=spec.beneficiary,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                metadata=_make_meta(attrs),
            )
            if spec.treatment is DiscountTreatment.SEPARATE_CASHFLOW
            else None
        )
        return DiscountOutcome(
            resolved=False,
            eligible=True,
            evaluation=evaluation,
            discount_amount=None,
            net_amount_after_discount=None,
            invoice_component=None,
            cashflow=cf,
        )

    disc_amt = evaluation.final_amount
    net_after = (spec.gross_invoice_amount - disc_amt) if spec.gross_invoice_amount is not None else None
    comp_attrs: dict[str, str] = {}
    if evaluation.basis_value is not None:
        comp_attrs["basis_value"] = str(evaluation.basis_value)
    if spec.rule.rate != _ZERO:
        comp_attrs["rate"] = str(spec.rule.rate)
    inv_comp = CashFlowComponent(
        component_id=f"discount-{spec.kind.value}",
        kind=CashFlowComponentKind.DISCOUNT,
        amount=disc_amt,
        currency=curr,
        direction=CashFlowDirection.RECEIVE,
        description=f"{spec.kind.value} discount",
        attributes=comp_attrs,
    )

    cf_out: CashFlow | None = None
    if spec.treatment is DiscountTreatment.SEPARATE_CASHFLOW:
        amt_obj: AnyCashFlowAmount = (
            ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance)
            if disc_amt == _ZERO
            else KnownAmount(
                value=disc_amt,
                currency=curr,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
        )
        cf_out = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.DISCOUNT,
            economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
            amount=amt_obj,
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            status=CashFlowStatus.CONFIRMED,
            payer=spec.grantor,
            receiver=spec.beneficiary,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            components=(
                CashFlowComponent(
                    component_id=f"discount-credit-{spec.kind.value}",
                    kind=CashFlowComponentKind.DISCOUNT,
                    amount=disc_amt,
                    currency=curr,
                    direction=direction,
                    description=f"{spec.kind.value} discount credit",
                    attributes=comp_attrs,
                ),
            ),
            metadata=_make_meta(attrs),
        )

    return DiscountOutcome(
        resolved=True,
        eligible=True,
        evaluation=evaluation,
        discount_amount=disc_amt,
        net_amount_after_discount=net_after,
        invoice_component=inv_comp,
        cashflow=cf_out,
    )
