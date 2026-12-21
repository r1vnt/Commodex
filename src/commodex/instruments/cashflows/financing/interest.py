"""Financing interest calculations: simple, compounded, fixed, floating, capped/floored, tiered, negative, PIK, and capitalised.

Accrual fractions ``alpha`` are delegated strictly to ``commodex.core.conventions.day_count.year_fraction``.
Payment-in-kind (PIK) and capitalised interest produce non-cash :class:`BalanceAdjustmentRecord` objects
rather than cash transfers.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ....core.conventions import day_count as dc
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance, KnownAmount, UnresolvedAmount, ZeroAmount
from ..base import CashFlow
from ..direction import resolve_signed_obligation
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
    "FinancingArrangementKind",
    "InterestCalculationMethod",
    "InterestSettlementMode",
    "InterestRateTier",
    "CompoundingSubPeriod",
    "BalanceAdjustmentRecord",
    "InterestCalculationSpec",
    "InterestCalculationResult",
    "build_interest_cashflow",
)


class FinancingArrangementKind(StrEnum):
    """Supported commodity financing structures."""

    COMMODITY_PREPAYMENT = "commodity_prepayment"
    PRE_EXPORT_FINANCE = "pre_export_finance"
    INVENTORY_FINANCING = "inventory_financing"
    BORROWING_BASE_FACILITY = "borrowing_base_facility"
    COMMODITY_REPO = "commodity_repo"
    WAREHOUSE_RECEIPT_FINANCING = "warehouse_receipt_financing"
    RECEIVABLES_FINANCING = "receivables_financing"
    TRADE_FINANCE = "trade_finance"
    SUPPLIER_FINANCING = "supplier_financing"
    OFFTAKE_FINANCING = "offtake_financing"
    STREAMING_AGREEMENT = "streaming_agreement"
    ROYALTY_FINANCING = "royalty_financing"
    PRECIOUS_METAL_LEASING = "precious_metal_leasing"
    STRUCTURED_COMMODITY_LOAN = "structured_commodity_loan"


class InterestCalculationMethod(StrEnum):
    """Accrual compounding method."""

    SIMPLE = "simple"
    COMPOUNDED = "compounded"


class InterestSettlementMode(StrEnum):
    """Distinguishes cash interest from non-cash PIK / capitalised balance adjustments."""

    CASH = "cash"
    PAYMENT_IN_KIND = "payment_in_kind"
    CAPITALISED = "capitalised"
    SPLIT_CASH_AND_PIK = "split_cash_and_pik"


@dataclass(frozen=True, slots=True, kw_only=True)
class InterestRateTier:
    """Progressive principal band with a tier-specific annual interest rate."""

    up_to_principal: Decimal | None
    annual_rate: Decimal

    def __post_init__(self) -> None:
        if self.up_to_principal is not None:
            u = _exact_decimal(self.up_to_principal, "up_to_principal")
            if u <= Decimal("0"):
                raise ValueError(f"up_to_principal must be > 0 (got {u})")
            object.__setattr__(self, "up_to_principal", u)
        object.__setattr__(self, "annual_rate", _exact_decimal(self.annual_rate, "annual_rate"))


@dataclass(frozen=True, slots=True, kw_only=True)
class CompoundingSubPeriod:
    """Single accrual sub-period within a compounded interest period."""

    start_date: date
    end_date: date
    annual_rate: Decimal

    def __post_init__(self) -> None:
        if type(self.start_date) is not date or type(self.end_date) is not date:
            raise TypeError("CompoundingSubPeriod bounds must be datetime.date instances")
        if self.end_date < self.start_date:
            raise ValueError("CompoundingSubPeriod end_date precedes start_date")
        object.__setattr__(self, "annual_rate", _exact_decimal(self.annual_rate, "annual_rate"))


@dataclass(frozen=True, slots=True, kw_only=True)
class BalanceAdjustmentRecord:
    """Non-cash balance adjustment for PIK interest, capitalised interest, or prepayment delivery offsets."""

    adjustment_id: str
    instrument_id: InstrumentId
    currency: CurrencyCode
    effective_date: date
    adjustment_kind: str
    amount: Decimal
    opening_balance: Decimal
    closing_balance: Decimal
    is_non_cash: bool = field(default=True, init=False)
    notes: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "adjustment_id", _text(self.adjustment_id, "adjustment_id"))
        object.__setattr__(
            self,
            "instrument_id",
            self.instrument_id if isinstance(self.instrument_id, InstrumentId) else InstrumentId(str(self.instrument_id)),
        )
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        if type(self.effective_date) is not date:
            raise TypeError("effective_date must be a datetime.date")
        object.__setattr__(self, "adjustment_kind", _text(self.adjustment_kind, "adjustment_kind"))
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "amount"))
        object.__setattr__(self, "opening_balance", _exact_decimal(self.opening_balance, "opening_balance"))
        object.__setattr__(self, "closing_balance", _exact_decimal(self.closing_balance, "closing_balance"))


@dataclass(frozen=True, slots=True, kw_only=True)
class InterestCalculationSpec:
    """Comprehensive interest calculation specification backed by Core day-count conventions."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    borrower: PartyReference
    lender: PartyReference
    principal: Decimal
    accrual_start: date
    accrual_end: date
    payment_date: date | None
    day_count_convention: dc.DayCountConvention | str = "ACT/360"
    method: InterestCalculationMethod = InterestCalculationMethod.SIMPLE
    settlement_mode: InterestSettlementMode = InterestSettlementMode.CASH
    arrangement_kind: FinancingArrangementKind = FinancingArrangementKind.STRUCTURED_COMMODITY_LOAN
    fixed_rate: Decimal | None = None
    floating_rate_key: str | None = None
    spread: Decimal = Decimal("0")
    rate_floor: Decimal | None = None
    rate_cap: Decimal | None = None
    allow_negative_rates: bool = False
    tiered_rates: Sequence[InterestRateTier] = ()
    compounding_subperiods: Sequence[CompoundingSubPeriod] = ()
    pik_fraction: Decimal = Decimal("0")
    cashflow_type: CashFlowType = CashFlowType.INTEREST
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        p = _exact_decimal(self.principal, "principal")
        if p < Decimal("0"):
            raise ValueError(f"principal must be >= 0 (got {p})")
        object.__setattr__(self, "principal", p)
        if type(self.accrual_start) is not date or type(self.accrual_end) is not date:
            raise TypeError("accrual_start and accrual_end must be datetime.date instances")
        if self.accrual_end < self.accrual_start:
            raise ValueError("accrual_end cannot precede accrual_start")
        m = (
            self.method
            if isinstance(self.method, InterestCalculationMethod)
            else InterestCalculationMethod(str(self.method))
        )
        sm = (
            self.settlement_mode
            if isinstance(self.settlement_mode, InterestSettlementMode)
            else InterestSettlementMode(str(self.settlement_mode))
        )
        ak = (
            self.arrangement_kind
            if isinstance(self.arrangement_kind, FinancingArrangementKind)
            else FinancingArrangementKind(str(self.arrangement_kind))
        )
        object.__setattr__(self, "method", m)
        object.__setattr__(self, "settlement_mode", sm)
        object.__setattr__(self, "arrangement_kind", ak)
        object.__setattr__(self, "spread", _exact_decimal(self.spread, "spread"))
        if self.fixed_rate is not None:
            object.__setattr__(self, "fixed_rate", _exact_decimal(self.fixed_rate, "fixed_rate"))
        if self.floating_rate_key is not None:
            object.__setattr__(self, "floating_rate_key", _text(self.floating_rate_key, "floating_rate_key"))
        if self.rate_floor is not None:
            object.__setattr__(self, "rate_floor", _exact_decimal(self.rate_floor, "rate_floor"))
        if self.rate_cap is not None:
            object.__setattr__(self, "rate_cap", _exact_decimal(self.rate_cap, "rate_cap"))
        if self.rate_floor is not None and self.rate_cap is not None and self.rate_cap < self.rate_floor:
            raise ValueError("rate_cap cannot be less than rate_floor")
        pf = _exact_decimal(self.pik_fraction, "pik_fraction")
        if pf < Decimal("0") or pf > Decimal("1"):
            raise ValueError(f"pik_fraction must lie in [0, 1] (got {pf})")
        object.__setattr__(self, "pik_fraction", pf)
        object.__setattr__(self, "tiered_rates", tuple(self.tiered_rates))
        object.__setattr__(self, "compounding_subperiods", tuple(self.compounding_subperiods))


@dataclass(frozen=True, slots=True, kw_only=True)
class InterestCalculationResult:
    """Interest accrual result separating cash transfers from non-cash PIK/capitalised balance adjustments."""

    year_fraction: Decimal
    effective_rate: Decimal | None
    total_accrued_interest: Decimal | None
    cashflow: CashFlow | None
    balance_adjustment: BalanceAdjustmentRecord | None = None


def _clamp_rate(
    raw_rate: Decimal,
    *,
    rate_floor: Decimal | None,
    rate_cap: Decimal | None,
    allow_negative_rates: bool,
) -> Decimal:
    eff = raw_rate
    if rate_floor is not None and eff < rate_floor:
        eff = rate_floor
    if not allow_negative_rates and eff < Decimal("0"):
        eff = Decimal("0")
    if rate_cap is not None and eff > rate_cap:
        eff = rate_cap
    return eff


def _tiered_weighted_interest(
    principal: Decimal,
    tiers: Sequence[InterestRateTier],
    alpha: Decimal,
    *,
    spread: Decimal,
    rate_floor: Decimal | None,
    rate_cap: Decimal | None,
    allow_negative_rates: bool,
) -> tuple[Decimal, Decimal]:
    remaining = principal
    prev_cap = Decimal("0")
    total_interest = Decimal("0")
    weighted_rate_sum = Decimal("0")
    for tier in tiers:
        if remaining <= Decimal("0"):
            break
        if tier.up_to_principal is None:
            band = remaining
        else:
            band = min(remaining, max(tier.up_to_principal - prev_cap, Decimal("0")))
            prev_cap = tier.up_to_principal
        eff_r = _clamp_rate(
            tier.annual_rate + spread,
            rate_floor=rate_floor,
            rate_cap=rate_cap,
            allow_negative_rates=allow_negative_rates,
        )
        total_interest += band * eff_r * alpha
        weighted_rate_sum += band * eff_r
        remaining -= band
    eff_avg_rate = (weighted_rate_sum / principal) if principal > Decimal("0") else Decimal("0")
    return (total_interest, eff_avg_rate)


def build_interest_cashflow(
    spec: InterestCalculationSpec,
    *,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> InterestCalculationResult:
    """Compute simple/compounded interest via Core ``year_fraction``; emit non-cash record for PIK/capitalised."""
    if not isinstance(spec, InterestCalculationSpec):
        raise TypeError(f"Expected InterestCalculationSpec, got {type(spec).__name__}")
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.borrower
    persp_id = persp.party_id if isinstance(persp, PartyReference) else str(persp)

    alpha = dc.year_fraction(spec.accrual_start, spec.accrual_end, spec.day_count_convention)
    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "financing_arrangement": spec.arrangement_kind.value,
            "interest_method": spec.method.value,
            "interest_settlement_mode": spec.settlement_mode.value,
            "day_count_convention": str(spec.day_count_convention),
        },
    )

    # 1. Compute accrued interest according to convention
    if spec.method is InterestCalculationMethod.COMPOUNDED:
        if not spec.compounding_subperiods:
            raise ValueError("InterestCalculationMethod.COMPOUNDED requires compounding_subperiods")
        growth = Decimal("1")
        for sub in spec.compounding_subperiods:
            sub_alpha = dc.year_fraction(sub.start_date, sub.end_date, spec.day_count_convention)
            eff_sub_r = _clamp_rate(
                sub.annual_rate + spec.spread,
                rate_floor=spec.rate_floor,
                rate_cap=spec.rate_cap,
                allow_negative_rates=spec.allow_negative_rates,
            )
            growth *= Decimal("1") + (eff_sub_r * sub_alpha)
        total_interest = spec.principal * (growth - Decimal("1"))
        eff_rate = ((growth - Decimal("1")) / alpha) if alpha > Decimal("0") else Decimal("0")
    elif spec.tiered_rates:
        total_interest, eff_rate = _tiered_weighted_interest(
            spec.principal,
            spec.tiered_rates,
            alpha,
            spread=spec.spread,
            rate_floor=spec.rate_floor,
            rate_cap=spec.rate_cap,
            allow_negative_rates=spec.allow_negative_rates,
        )
    elif spec.floating_rate_key is not None:
        raw_obs = (observations or {}).get(spec.floating_rate_key)
        if raw_obs is None:
            unres_cf = CashFlow(
                cashflow_id=CashFlowId(str(spec.cashflow_id)),
                instrument_id=InstrumentId(str(spec.instrument_id)),
                cashflow_type=spec.cashflow_type,
                amount=UnresolvedAmount(
                    currency=ccy,
                    unresolved_reason="missing_floating_interest_rate",
                    outstanding_inputs=(spec.floating_rate_key,),
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                ),
                currency=ccy,
                direction=CashFlowDirection.PAY if persp_id == spec.borrower.party_id else CashFlowDirection.RECEIVE,
                payment_date=spec.payment_date,
                determination_date=spec.determination_date,
                accrual_start=spec.accrual_start,
                accrual_end=spec.accrual_end,
                payer=spec.borrower,
                receiver=spec.lender,
                leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
                obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
                economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
                status=CashFlowStatus.UNRESOLVED,
                state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
                metadata=meta,
            )
            return InterestCalculationResult(
                year_fraction=alpha,
                effective_rate=None,
                total_accrued_interest=None,
                cashflow=unres_cf,
                balance_adjustment=None,
            )
        obs_rate = _exact_decimal(raw_obs, spec.floating_rate_key)
        eff_rate = _clamp_rate(
            obs_rate + spec.spread,
            rate_floor=spec.rate_floor,
            rate_cap=spec.rate_cap,
            allow_negative_rates=spec.allow_negative_rates,
        )
        total_interest = spec.principal * eff_rate * alpha
    else:
        if spec.fixed_rate is None:
            raise ValueError("Simple InterestCalculationSpec requires fixed_rate, floating_rate_key, or tiered_rates")
        eff_rate = _clamp_rate(
            spec.fixed_rate + spec.spread,
            rate_floor=spec.rate_floor,
            rate_cap=spec.rate_cap,
            allow_negative_rates=spec.allow_negative_rates,
        )
        total_interest = spec.principal * eff_rate * alpha

    if spec.precision_policy is not None:
        sign = Decimal("-1") if total_interest < Decimal("0") else Decimal("1")
        total_interest = sign * spec.precision_policy.apply(abs(total_interest))

    # 2. Separate PIK / capitalised non-cash balance adjustments from cash transfers
    if spec.settlement_mode in (InterestSettlementMode.PAYMENT_IN_KIND, InterestSettlementMode.CAPITALISED):
        bal_adj = BalanceAdjustmentRecord(
            adjustment_id=f"BAL-{spec.cashflow_id}",
            instrument_id=InstrumentId(str(spec.instrument_id)),
            currency=ccy,
            effective_date=spec.payment_date or spec.accrual_end,
            adjustment_kind=spec.settlement_mode.value,
            amount=total_interest,
            opening_balance=spec.principal,
            closing_balance=spec.principal + total_interest,
            notes="Non-cash interest capitalised into principal balance; no cash transfer",
        )
        return InterestCalculationResult(
            year_fraction=alpha,
            effective_rate=eff_rate,
            total_accrued_interest=total_interest,
            cashflow=None,
            balance_adjustment=bal_adj,
        )

    bal_adj_opt: BalanceAdjustmentRecord | None = None
    cash_portion = total_interest
    if spec.settlement_mode is InterestSettlementMode.SPLIT_CASH_AND_PIK and spec.pik_fraction > Decimal("0"):
        pik_part = total_interest * spec.pik_fraction
        if spec.precision_policy is not None:
            sign_p = Decimal("-1") if pik_part < Decimal("0") else Decimal("1")
            pik_part = sign_p * spec.precision_policy.apply(abs(pik_part))
        cash_portion = total_interest - pik_part
        bal_adj_opt = BalanceAdjustmentRecord(
            adjustment_id=f"PIK-{spec.cashflow_id}",
            instrument_id=InstrumentId(str(spec.instrument_id)),
            currency=ccy,
            effective_date=spec.payment_date or spec.accrual_end,
            adjustment_kind="payment_in_kind_portion",
            amount=pik_part,
            opening_balance=spec.principal,
            closing_balance=spec.principal + pik_part,
        )

    obl = resolve_signed_obligation(cash_portion, str(ccy), nominal_payer=spec.borrower, nominal_receiver=spec.lender)
    known = {
        "principal": spec.principal,
        "effective_rate": eff_rate,
        "year_fraction": alpha,
        "total_accrued_interest": total_interest,
    }
    if obl.magnitude == Decimal("0"):
        amt: KnownAmount | ZeroAmount = ZeroAmount(
            currency=ccy,
            reason="zero_interest_accrual",
            formula="I = P * r * alpha",
            known_inputs=known,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.EXTINGUISHED,
        )
    else:
        amt = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula="I = P * r * alpha" if spec.method is InterestCalculationMethod.SIMPLE else "I = P * (prod(1 + r_k * alpha_k) - 1)",
            known_inputs=known,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

    cf = CashFlow(
        cashflow_id=CashFlowId(str(spec.cashflow_id)),
        instrument_id=InstrumentId(str(spec.instrument_id)),
        cashflow_type=spec.cashflow_type,
        amount=amt,
        currency=ccy,
        direction=obl.direction_for(persp),
        payment_date=spec.payment_date,
        determination_date=spec.determination_date,
        accrual_start=spec.accrual_start,
        accrual_end=spec.accrual_end,
        payer=obl.payer,
        receiver=obl.receiver,
        leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
        obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
        economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
        status=CashFlowStatus.CONFIRMED,
        state=state,
        metadata=meta,
    )
    return InterestCalculationResult(
        year_fraction=alpha,
        effective_rate=eff_rate,
        total_accrued_interest=total_interest,
        cashflow=cf,
        balance_adjustment=bal_adj_opt,
    )
