"""Contractual late-payment interest (via Core day-count conventions) and administrative late charges."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from ....core.conventions import day_count as dc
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
    InvoiceId,
    LegId,
    ObligationId,
    TradeId,
)
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .fees import _enrich_metadata

__all__ = (
    "LatePaymentChargeMode",
    "LatePaymentSpec",
    "LatePaymentOutcome",
    "build_late_payment_cashflow",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class LatePaymentChargeMode(StrEnum):
    """Contractual calculation basis for overdue payment interest and fees."""

    SIMPLE_INTEREST = "simple_interest"
    DAILY_COMPOUNDED_INTEREST = "daily_compounded_interest"
    FIXED_FEE = "fixed_fee"
    PERCENTAGE_SURCHARGE = "percentage_surcharge"
    INTEREST_PLUS_FIXED_FEE = "interest_plus_fixed_fee"


@dataclass(frozen=True, slots=True, kw_only=True)
class LatePaymentSpec:
    """Specification for late-payment interest and/or administrative late charges."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    due_date: date
    payment_date: date | None
    overdue_amount: Decimal | None
    mode: LatePaymentChargeMode = LatePaymentChargeMode.SIMPLE_INTEREST
    settlement_or_as_of_date: date | None = None
    grace_period_days: int = 0
    accrue_from_due_date_after_grace: bool = True
    annual_interest_rate: Decimal = _ZERO
    day_count_convention: dc.DayCountConvention | str = "ACT/360"
    compounding_basis_days: int = 360
    fixed_charge_amount: Decimal = _ZERO
    surcharge_rate: Decimal = _ZERO
    minimum_charge: Decimal | None = None
    maximum_charge: Decimal | None = None
    economic_purpose: EconomicPurpose = EconomicPurpose.COMPENSATION
    invoice_id: InvoiceId | str | None = None
    trade_id: TradeId | str | None = None
    contract_id: ContractId | str | None = None
    agreement_id: AgreementId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    settlement_method: SettlementMethod | None = None
    netting_eligibility: NettingEligibility = NettingEligibility.ELIGIBLE
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        m = self.mode if isinstance(self.mode, LatePaymentChargeMode) else LatePaymentChargeMode(str(self.mode))
        ep = (
            self.economic_purpose
            if isinstance(self.economic_purpose, EconomicPurpose)
            else EconomicPurpose(str(self.economic_purpose))
        )
        if not isinstance(self.grace_period_days, int) or isinstance(self.grace_period_days, bool) or self.grace_period_days < 0:
            raise ValueError("grace_period_days must be a non-negative integer")
        if not isinstance(self.compounding_basis_days, int) or isinstance(self.compounding_basis_days, bool) or self.compounding_basis_days <= 0:
            raise ValueError("compounding_basis_days must be a positive integer")

        oa: Decimal | None = None
        if self.overdue_amount is not None:
            oa = _exact_decimal(self.overdue_amount, "LatePaymentSpec.overdue_amount")
            if oa < _ZERO:
                raise ValueError("overdue_amount must be >= 0")

        air = _exact_decimal(self.annual_interest_rate, "LatePaymentSpec.annual_interest_rate")
        fca = _exact_decimal(self.fixed_charge_amount, "LatePaymentSpec.fixed_charge_amount")
        sr = _exact_decimal(self.surcharge_rate, "LatePaymentSpec.surcharge_rate")
        if air < _ZERO or fca < _ZERO or sr < _ZERO:
            raise ValueError("annual_interest_rate, fixed_charge_amount, and surcharge_rate must be >= 0")

        min_c: Decimal | None = None
        max_c: Decimal | None = None
        if self.minimum_charge is not None:
            min_c = _exact_decimal(self.minimum_charge, "LatePaymentSpec.minimum_charge")
            if min_c < _ZERO:
                raise ValueError("minimum_charge must be >= 0")
        if self.maximum_charge is not None:
            max_c = _exact_decimal(self.maximum_charge, "LatePaymentSpec.maximum_charge")
            if max_c < _ZERO:
                raise ValueError("maximum_charge must be >= 0")
        if min_c is not None and max_c is not None and max_c < min_c:
            raise ValueError("maximum_charge cannot be less than minimum_charge")

        object.__setattr__(self, "mode", m)
        object.__setattr__(self, "economic_purpose", ep)
        object.__setattr__(self, "overdue_amount", oa)
        object.__setattr__(self, "annual_interest_rate", air)
        object.__setattr__(self, "fixed_charge_amount", fca)
        object.__setattr__(self, "surcharge_rate", sr)
        object.__setattr__(self, "minimum_charge", min_c)
        object.__setattr__(self, "maximum_charge", max_c)


@dataclass(frozen=True, slots=True, kw_only=True)
class LatePaymentOutcome:
    """Result of computing a contractual late-payment charge with interest/fee decomposition."""

    resolved: bool
    overdue_days: int | None
    within_grace_period: bool
    interest_component: Decimal | None
    fee_component: Decimal | None
    total_charge: Decimal | None
    minimum_applied: bool = False
    maximum_applied: bool = False
    cashflow: CashFlow


def build_late_payment_cashflow(
    spec: LatePaymentSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> LatePaymentOutcome:
    """Evaluate contractual late-payment interest and charges, respecting grace periods and Core day counts."""
    if not isinstance(spec, LatePaymentSpec):
        raise TypeError(f"Expected LatePaymentSpec, got {type(spec).__name__}")

    curr = spec.currency if isinstance(spec.currency, CurrencyCode) else CurrencyCode(spec.currency)
    perspective = perspective_party if perspective_party is not None else spec.payer
    direction = direction_for_party(perspective, payer=spec.payer, receiver=spec.receiver)

    attrs = {
        **dict(spec.metadata.attributes),
        "late_payment_mode": spec.mode.value,
        "due_date": spec.due_date.isoformat(),
        "grace_period_days": spec.grace_period_days,
    }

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
        )

    missing: list[str] = []
    if spec.settlement_or_as_of_date is None:
        missing.append("settlement_or_as_of_date")
    if spec.mode is not LatePaymentChargeMode.FIXED_FEE and spec.overdue_amount is None:
        missing.append("overdue_amount")

    if missing:
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.LATE_PAYMENT,
            economic_purpose=spec.economic_purpose,
            amount=UnresolvedAmount(
                currency=curr,
                outstanding_inputs=tuple(missing),
                unresolved_reason=f"Missing required late-payment inputs: {', '.join(missing)}",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            ),
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            status=CashFlowStatus.UNRESOLVED,
            payer=spec.payer,
            receiver=spec.receiver,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return LatePaymentOutcome(
            resolved=False,
            overdue_days=None,
            within_grace_period=False,
            interest_component=None,
            fee_component=None,
            total_charge=None,
            cashflow=cf,
        )

    assert spec.settlement_or_as_of_date is not None
    grace_cutoff = spec.due_date + timedelta(days=spec.grace_period_days)
    raw_overdue_days = max((spec.settlement_or_as_of_date - spec.due_date).days, 0)

    if spec.settlement_or_as_of_date <= grace_cutoff:
        attrs["overdue_days"] = raw_overdue_days
        attrs["within_grace_period"] = True
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.LATE_PAYMENT,
            economic_purpose=spec.economic_purpose,
            amount=ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance),
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            status=CashFlowStatus.CONFIRMED,
            payer=spec.payer,
            receiver=spec.receiver,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return LatePaymentOutcome(
            resolved=True,
            overdue_days=raw_overdue_days,
            within_grace_period=True,
            interest_component=_ZERO,
            fee_component=_ZERO,
            total_charge=_ZERO,
            cashflow=cf,
        )

    accrual_start = spec.due_date if spec.accrue_from_due_date_after_grace else grace_cutoff
    accrual_end = spec.settlement_or_as_of_date
    billable_days = (accrual_end - accrual_start).days

    interest_amt = _ZERO
    fee_amt = _ZERO
    components: list[CashFlowComponent] = []

    if spec.mode in {LatePaymentChargeMode.SIMPLE_INTEREST, LatePaymentChargeMode.INTEREST_PLUS_FIXED_FEE}:
        assert spec.overdue_amount is not None
        alpha = dc.year_fraction(accrual_start, accrual_end, spec.day_count_convention)
        interest_amt = spec.overdue_amount * spec.annual_interest_rate * alpha
        components.append(
            CashFlowComponent(
                component_id="late-payment-interest",
                kind=CashFlowComponentKind.INTEREST,
                amount=interest_amt,
                currency=curr,
                direction=direction,
                description=f"Late-payment simple interest ({billable_days}d, {spec.day_count_convention})",
                attributes={"overdue_amount": str(spec.overdue_amount), "annual_rate": str(spec.annual_interest_rate)},
            )
        )
        if spec.mode is LatePaymentChargeMode.INTEREST_PLUS_FIXED_FEE and spec.fixed_charge_amount > _ZERO:
            fee_amt = spec.fixed_charge_amount
            components.append(
                CashFlowComponent(
                    component_id="late-payment-admin-fee",
                    kind=CashFlowComponentKind.FEE,
                    amount=fee_amt,
                    currency=curr,
                    direction=direction,
                    description="Late-payment administrative charge",
                )
            )
    elif spec.mode is LatePaymentChargeMode.DAILY_COMPOUNDED_INTEREST:
        assert spec.overdue_amount is not None
        daily_rate = spec.annual_interest_rate / Decimal(spec.compounding_basis_days)
        growth = (_ONE + daily_rate) ** billable_days - _ONE
        interest_amt = spec.overdue_amount * growth
        components.append(
            CashFlowComponent(
                component_id="late-payment-compounded-interest",
                kind=CashFlowComponentKind.INTEREST,
                amount=interest_amt,
                currency=curr,
                direction=direction,
                description=f"Daily compounded late-payment interest ({billable_days}d, basis {spec.compounding_basis_days})",
                attributes={"overdue_amount": str(spec.overdue_amount), "annual_rate": str(spec.annual_interest_rate)},
            )
        )
    elif spec.mode is LatePaymentChargeMode.FIXED_FEE:
        fee_amt = spec.fixed_charge_amount
        components.append(
            CashFlowComponent(
                component_id="late-payment-fixed-fee",
                kind=CashFlowComponentKind.FEE,
                amount=fee_amt,
                currency=curr,
                direction=direction,
                description="Contractual fixed late-payment charge",
            )
        )
    elif spec.mode is LatePaymentChargeMode.PERCENTAGE_SURCHARGE:
        assert spec.overdue_amount is not None
        fee_amt = spec.overdue_amount * spec.surcharge_rate
        components.append(
            CashFlowComponent(
                component_id="late-payment-surcharge",
                kind=CashFlowComponentKind.PENALTY,
                amount=fee_amt,
                currency=curr,
                direction=direction,
                description="Contractual percentage late-payment surcharge",
                attributes={"overdue_amount": str(spec.overdue_amount), "surcharge_rate": str(spec.surcharge_rate)},
            )
        )
    else:  # pragma: no cover
        raise ValueError(f"Unsupported LatePaymentChargeMode: {spec.mode!r}")

    raw_total = interest_amt + fee_amt
    final_total = raw_total
    min_applied = False
    max_applied = False
    if spec.minimum_charge is not None and final_total < spec.minimum_charge:
        final_total = spec.minimum_charge
        min_applied = True
    if spec.maximum_charge is not None and final_total > spec.maximum_charge:
        final_total = spec.maximum_charge
        max_applied = True

    amount: AnyCashFlowAmount = (
        ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance)
        if final_total == _ZERO
        else KnownAmount(
            value=final_total,
            currency=curr,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
    )

    attrs["overdue_days"] = raw_overdue_days
    attrs["billable_days"] = billable_days
    attrs["within_grace_period"] = False
    attrs["minimum_applied"] = min_applied
    attrs["maximum_applied"] = max_applied

    cf = CashFlow(
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=CashFlowType.LATE_PAYMENT,
        economic_purpose=spec.economic_purpose,
        amount=amount,
        currency=curr,
        direction=direction,
        payment_date=spec.payment_date,
        accrual_start=accrual_start,
        accrual_end=accrual_end,
        status=CashFlowStatus.CONFIRMED,
        payer=spec.payer,
        receiver=spec.receiver,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        components=tuple(components),
        metadata=_make_meta(attrs),
    )
    return LatePaymentOutcome(
        resolved=True,
        overdue_days=raw_overdue_days,
        within_grace_period=False,
        interest_component=interest_amt,
        fee_component=fee_amt,
        total_charge=final_total,
        minimum_applied=min_applied,
        maximum_applied=max_applied,
        cashflow=cf,
    )
