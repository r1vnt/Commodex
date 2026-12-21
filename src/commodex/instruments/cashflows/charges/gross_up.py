"""Contractually specified tax withholding gross-up compensation cashflows."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import (
    AmountPrecisionPolicy,
    AmountProvenance,
    AnyCashFlowAmount,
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
    ContractId,
    CurrencyCode,
    InstrumentId,
    LegId,
    ObligationId,
    TradeId,
)
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .fees import _enrich_metadata
from .taxes import TaxRuleReference

__all__ = (
    "GrossUpMode",
    "GrossUpSpec",
    "GrossUpOutcome",
    "build_gross_up_cashflows",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class GrossUpMode(StrEnum):
    """Contractual gross-up calculation convention."""

    FULL_TAX_ON_TAX = "full_tax_on_tax"
    SIMPLE_REIMBURSEMENT = "simple_reimbursement"


@dataclass(frozen=True, slots=True, kw_only=True)
class GrossUpSpec:
    """Contractual withholding-tax gross-up specification (user-supplied rate, zero hardcoded treaties)."""

    gross_up_cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    payee: PartyReference
    payment_date: date | None
    target_net_amount: Decimal | None
    withholding_rate: Decimal
    mode: GrossUpMode = GrossUpMode.FULL_TAX_ON_TAX
    maximum_gross_up_rate: Decimal | None = None
    maximum_gross_up_amount: Decimal | None = None
    tax_authority: PartyReference | None = None
    withholding_cashflow_id: CashFlowId | str | None = None
    rule_reference: TaxRuleReference | None = None
    determination_date: date | None = None
    trade_id: TradeId | str | None = None
    contract_id: ContractId | str | None = None
    agreement_id: AgreementId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    settlement_method: SettlementMethod | None = None
    netting_eligibility: NettingEligibility = NettingEligibility.INELIGIBLE
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        m = self.mode if isinstance(self.mode, GrossUpMode) else GrossUpMode(str(self.mode))
        r = _exact_decimal(self.withholding_rate, "GrossUpSpec.withholding_rate")
        if r < _ZERO or r >= _ONE:
            raise ValueError(f"GrossUpSpec.withholding_rate must be in [0, 1), got {r}")

        tna: Decimal | None = None
        if self.target_net_amount is not None:
            tna = _exact_decimal(self.target_net_amount, "GrossUpSpec.target_net_amount")
            if tna < _ZERO:
                raise ValueError("GrossUpSpec.target_net_amount must be >= 0")

        max_r: Decimal | None = None
        if self.maximum_gross_up_rate is not None:
            max_r = _exact_decimal(self.maximum_gross_up_rate, "GrossUpSpec.maximum_gross_up_rate")
            if max_r < _ZERO or max_r >= _ONE:
                raise ValueError(f"maximum_gross_up_rate must be in [0, 1), got {max_r}")

        max_a: Decimal | None = None
        if self.maximum_gross_up_amount is not None:
            max_a = _exact_decimal(self.maximum_gross_up_amount, "GrossUpSpec.maximum_gross_up_amount")
            if max_a < _ZERO:
                raise ValueError("maximum_gross_up_amount must be >= 0")

        if self.tax_authority is not None and self.withholding_cashflow_id is None:
            raise ValueError("withholding_cashflow_id is required when tax_authority is provided")

        object.__setattr__(self, "mode", m)
        object.__setattr__(self, "withholding_rate", r)
        object.__setattr__(self, "target_net_amount", tna)
        object.__setattr__(self, "maximum_gross_up_rate", max_r)
        object.__setattr__(self, "maximum_gross_up_amount", max_a)


@dataclass(frozen=True, slots=True, kw_only=True)
class GrossUpOutcome:
    """Reconciled gross-up compensation and optional withholding cashflows."""

    resolved: bool
    target_net_amount: Decimal | None
    gross_amount: Decimal | None
    gross_up_amount: Decimal | None
    withholding_amount: Decimal | None
    actual_net_to_payee: Decimal | None
    effective_gross_up_factor: Decimal | None
    cap_applied: bool = False
    gross_up_cashflow: CashFlow
    withholding_cashflow: CashFlow | None = None


def build_gross_up_cashflows(
    spec: GrossUpSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> GrossUpOutcome:
    """Calculate contractual withholding gross-up compensation and optional withholding remittance."""
    if not isinstance(spec, GrossUpSpec):
        raise TypeError(f"Expected GrossUpSpec, got {type(spec).__name__}")

    curr = spec.currency if isinstance(spec.currency, CurrencyCode) else CurrencyCode(spec.currency)
    perspective = perspective_party if perspective_party is not None else spec.payer
    gu_dir = direction_for_party(perspective, payer=spec.payer, receiver=spec.payee)

    attrs = {
        **dict(spec.metadata.attributes),
        "gross_up_mode": spec.mode.value,
        "withholding_rate": str(spec.withholding_rate),
    }
    if spec.rule_reference is not None:
        attrs["tax_rule_id"] = spec.rule_reference.rule_id
        attrs["tax_rule_validated_externally"] = spec.rule_reference.validated_externally
        if spec.rule_reference.jurisdiction_label is not None:
            attrs["tax_jurisdiction_label"] = spec.rule_reference.jurisdiction_label

    def _make_meta(extra: dict[str, object]) -> CashFlowMetadata:
        return _enrich_metadata(
            spec.metadata,
            attributes=extra,
            settlement_method=spec.settlement_method,
            netting_eligibility=spec.netting_eligibility,
            trade_id=spec.trade_id,
            contract_id=spec.contract_id,
            agreement_id=spec.agreement_id,
        )

    if spec.target_net_amount is None:
        unresolved = UnresolvedAmount(
            currency=curr,
            outstanding_inputs=("target_net_amount",),
            unresolved_reason="Missing target net payment amount for withholding gross-up",
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        gu_cf = CashFlow(
            cashflow_id=spec.gross_up_cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.GROSS_UP,
            economic_purpose=EconomicPurpose.TAX,
            amount=unresolved,
            currency=curr,
            direction=gu_dir,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            status=CashFlowStatus.UNRESOLVED,
            payer=spec.payer,
            receiver=spec.payee,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return GrossUpOutcome(
            resolved=False,
            target_net_amount=None,
            gross_amount=None,
            gross_up_amount=None,
            withholding_amount=None,
            actual_net_to_payee=None,
            effective_gross_up_factor=None,
            gross_up_cashflow=gu_cf,
            withholding_cashflow=None,
        )

    net_target = spec.target_net_amount
    r_actual = spec.withholding_rate
    r_covered = r_actual
    cap_applied = False
    if spec.maximum_gross_up_rate is not None and r_covered > spec.maximum_gross_up_rate:
        r_covered = spec.maximum_gross_up_rate
        cap_applied = True

    if spec.mode is GrossUpMode.FULL_TAX_ON_TAX:
        uncapped_gross_up = (net_target * r_covered) / (_ONE - r_covered)
    else:
        uncapped_gross_up = net_target * r_covered

    gross_up_amt = uncapped_gross_up
    if spec.maximum_gross_up_amount is not None and gross_up_amt > spec.maximum_gross_up_amount:
        gross_up_amt = spec.maximum_gross_up_amount
        cap_applied = True

    gross_amt = net_target + gross_up_amt
    withholding_amt = gross_amt * r_actual
    actual_net = gross_amt - withholding_amt
    factor = (gross_amt / net_target) if net_target > _ZERO else _ONE

    gu_amount_obj: AnyCashFlowAmount = (
        ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance)
        if gross_up_amt == _ZERO
        else KnownAmount(
            value=gross_up_amt,
            currency=curr,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
    )

    attrs["gross_up_cap_applied"] = cap_applied
    attrs["effective_gross_up_factor"] = str(factor)
    attrs["gross_amount"] = str(gross_amt)
    attrs["withholding_amount"] = str(withholding_amt)
    attrs["actual_net_to_payee"] = str(actual_net)

    gu_cf = CashFlow(
        cashflow_id=spec.gross_up_cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=CashFlowType.GROSS_UP,
        economic_purpose=EconomicPurpose.TAX,
        amount=gu_amount_obj,
        currency=curr,
        direction=gu_dir,
        payment_date=spec.payment_date,
        determination_date=spec.determination_date,
        status=CashFlowStatus.CONFIRMED,
        payer=spec.payer,
        receiver=spec.payee,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        components=(
            CashFlowComponent(
                component_id="tax-gross-up",
                kind=CashFlowComponentKind.TAX,
                amount=gross_up_amt,
                currency=curr,
                direction=gu_dir,
                description=f"Contractual withholding gross-up ({spec.mode.value})",
                taxable=False,
                attributes={"target_net_amount": str(net_target), "rate_covered": str(r_covered)},
            ),
        ),
        metadata=_make_meta(attrs),
    )

    wh_cf: CashFlow | None = None
    if spec.tax_authority is not None and spec.withholding_cashflow_id is not None:
        wh_dir = direction_for_party(perspective, payer=spec.payer, receiver=spec.tax_authority)
        wh_amount_obj: AnyCashFlowAmount = (
            ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance)
            if withholding_amt == _ZERO
            else KnownAmount(
                value=withholding_amt,
                currency=curr,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
        )
        wh_cf = CashFlow(
            cashflow_id=spec.withholding_cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.WITHHOLDING,
            economic_purpose=EconomicPurpose.TAX,
            amount=wh_amount_obj,
            currency=curr,
            direction=wh_dir,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            status=CashFlowStatus.CONFIRMED,
            payer=spec.payer,
            receiver=spec.tax_authority,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            components=(
                CashFlowComponent(
                    component_id="tax-withholding",
                    kind=CashFlowComponentKind.TAX,
                    amount=withholding_amt,
                    currency=curr,
                    direction=wh_dir,
                    description="Withholding tax remittance on grossed-up payment",
                    taxable=False,
                    attributes={"gross_amount": str(gross_amt), "withholding_rate": str(r_actual)},
                ),
            ),
            metadata=_make_meta(attrs),
        )

    return GrossUpOutcome(
        resolved=True,
        target_net_amount=net_target,
        gross_amount=gross_amt,
        gross_up_amount=gross_up_amt,
        withholding_amount=withholding_amt,
        actual_net_to_payee=actual_net,
        effective_gross_up_factor=factor,
        cap_applied=cap_applied,
        gross_up_cashflow=gu_cf,
        withholding_cashflow=wh_cf,
    )
