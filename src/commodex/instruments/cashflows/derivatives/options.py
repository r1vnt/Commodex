"""Option premiums (upfront, deferred, periodic, futures-style), exercise/expiry settlement, rebates, and strategies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.contingent import ContingentCashFlowSpec, ContingentEventStatus, build_contingent_cashflow
from ..contractual.premiums import PremiumCashFlowSpec, PremiumScheduleKind, build_premium_cashflows
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .exercise_settlement import ExerciseOutcomeKind, ExerciseSettlementOutcome, PositionOutcomeEvent, build_exercise_settlement
from .final_settlement import build_final_settlement_cashflow
from .variation_margin import TradeFill, VariationMarginResult, calculate_variation_margin

__all__ = (
    "OptionPremiumStyle",
    "OptionCashFlowSpec",
    "OptionStrategyResult",
    "build_option_premium_cashflows",
    "build_futures_style_option_premium_mtm",
    "build_option_expiry_or_exercise",
    "build_option_rebate_cashflow",
    "build_option_strategy_cashflows",
)


class OptionPremiumStyle(StrEnum):
    """Premium payment convention for commodity options."""

    UPFRONT = "upfront"
    DEFERRED = "deferred"
    PERIODIC = "periodic"
    FUTURES_STYLE = "futures_style"


@dataclass(frozen=True, slots=True, kw_only=True)
class OptionCashFlowSpec:
    """Option cashflow specification covering premium style, settlement kind, barrier rebates, and payoff."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    holder: PartyReference
    writer: PartyReference
    premium_style: OptionPremiumStyle = OptionPremiumStyle.UPFRONT
    total_premium: Decimal = Decimal("0")
    premium_payment_date: date | None = None
    premium_payment_dates: tuple[date, ...] = ()
    outcome_kind: ExerciseOutcomeKind = ExerciseOutcomeKind.CASH
    payoff: PayoffProtocol | None = None
    underlying_instrument_id: InstrumentId | str | None = None
    strike_price: Decimal | None = None
    contract_quantity: Decimal | None = None
    is_long_underlying_on_exercise: bool = True
    expiry_date: date | None = None
    settlement_payment_date: date | None = None
    rebate_amount: Decimal | None = None
    rebate_event_name: str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        ps = (
            self.premium_style
            if isinstance(self.premium_style, OptionPremiumStyle)
            else OptionPremiumStyle(str(self.premium_style))
        )
        ok = (
            self.outcome_kind
            if isinstance(self.outcome_kind, ExerciseOutcomeKind)
            else ExerciseOutcomeKind(str(self.outcome_kind))
        )
        object.__setattr__(self, "premium_style", ps)
        object.__setattr__(self, "outcome_kind", ok)
        object.__setattr__(self, "total_premium", _exact_decimal(self.total_premium, "total_premium"))
        object.__setattr__(self, "premium_payment_dates", tuple(self.premium_payment_dates))
        if self.strike_price is not None:
            object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        if self.contract_quantity is not None:
            object.__setattr__(self, "contract_quantity", _exact_decimal(self.contract_quantity, "contract_quantity"))
        if self.rebate_amount is not None:
            object.__setattr__(self, "rebate_amount", _exact_decimal(self.rebate_amount, "rebate_amount"))


@dataclass(frozen=True, slots=True, kw_only=True)
class OptionStrategyResult:
    """Aggregated cashflows and position outcomes across all legs of an option strategy."""

    premium_cashflows: tuple[CashFlow, ...]
    settlement_cashflows: tuple[CashFlow, ...]
    position_events: tuple[PositionOutcomeEvent, ...]


def build_option_premium_cashflows(
    spec: OptionCashFlowSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Generate upfront, deferred, or periodic option premium cashflows (use MTM helper for futures-style)."""
    if not isinstance(spec, OptionCashFlowSpec):
        raise TypeError(f"Expected OptionCashFlowSpec, got {type(spec).__name__}")
    if spec.premium_style is OptionPremiumStyle.FUTURES_STYLE:
        # Futures-style options do NOT exchange upfront cash premium; premium is settled via daily MTM
        return ()
    kind_map = {
        OptionPremiumStyle.UPFRONT: PremiumScheduleKind.UPFRONT,
        OptionPremiumStyle.DEFERRED: PremiumScheduleKind.DEFERRED,
        OptionPremiumStyle.PERIODIC: PremiumScheduleKind.PERIODIC,
    }
    return build_premium_cashflows(
        PremiumCashFlowSpec(
            cashflow_id_prefix=f"{spec.cashflow_id_prefix}-PREM",
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.holder,
            receiver=spec.writer,
            total_premium=spec.total_premium,
            kind=kind_map[spec.premium_style],
            payment_date=spec.premium_payment_date,
            payment_dates=spec.premium_payment_dates,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=spec.metadata,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.holder,
    )


def build_futures_style_option_premium_mtm(
    spec: OptionCashFlowSpec,
    *,
    period_id: str,
    settlement_date: date,
    payment_date: date | None,
    opening_contracts: Decimal,
    previous_option_price: Decimal | None,
    current_option_price: Decimal,
    contract_multiplier: Decimal = Decimal("1"),
    trades: Sequence[TradeFill] = (),
    perspective_party: PartyReference | str | None = None,
) -> VariationMarginResult:
    """Compute daily mark-to-market variation settlement for a futures-style margined option."""
    if spec.premium_style is not OptionPremiumStyle.FUTURES_STYLE:
        raise ValueError("build_futures_style_option_premium_mtm requires premium_style=OptionPremiumStyle.FUTURES_STYLE")
    return calculate_variation_margin(
        cashflow_id=f"{spec.cashflow_id_prefix}-FSP-{period_id}",
        instrument_id=spec.instrument_id,
        currency=spec.currency,
        holder=spec.holder,
        clearing_house=spec.writer,
        settlement_date=settlement_date,
        payment_date=payment_date,
        opening_position=opening_contracts,
        previous_settlement_price=previous_option_price,
        current_settlement_price=current_option_price,
        contract_multiplier=contract_multiplier,
        trades=trades,
        cashflow_type=CashFlowType.VARIATION_MARGIN,
        economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
        perspective_party=perspective_party if perspective_party is not None else spec.holder,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=spec.metadata,
    )


def build_option_expiry_or_exercise(
    spec: OptionCashFlowSpec,
    *,
    exercise_date: date | None = None,
    is_early_exercise: bool = False,
    exercised_fraction: Decimal = Decimal("1"),
    exercised_quantity: Decimal | None = None,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    already_settled_variation: Decimal = Decimal("0"),
    perspective_party: PartyReference | str | None = None,
) -> ExerciseSettlementOutcome:
    """Resolve cash expiry, early/partial exercise, or exercise into futures/swap/physical position.

    Exercise into a futures position creates a :class:`PositionOutcomeEvent` without generating a
    duplicate cash payoff.
    """
    if not isinstance(spec, OptionCashFlowSpec):
        raise TypeError(f"Expected OptionCashFlowSpec, got {type(spec).__name__}")
    ex_date = exercise_date or spec.expiry_date
    if ex_date is None:
        raise ValueError("Either exercise_date or spec.expiry_date must be provided")

    eff_qty = exercised_quantity
    if eff_qty is None and spec.contract_quantity is not None:
        eff_qty = spec.contract_quantity * _exact_decimal(exercised_fraction, "exercised_fraction")

    if spec.outcome_kind is not ExerciseOutcomeKind.CASH or is_early_exercise or _exact_decimal(exercised_fraction) != Decimal("1"):
        return build_exercise_settlement(
            cashflow_id=f"{spec.cashflow_id_prefix}-EX",
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            holder=spec.holder,
            writer=spec.writer,
            exercise_date=ex_date,
            payment_date=spec.settlement_payment_date,
            outcome_kind=spec.outcome_kind,
            payoff=spec.payoff,
            payoff_context=payoff_context,
            observations=observations,
            exercised_fraction=exercised_fraction,
            exercised_quantity=eff_qty,
            underlying_instrument_id=spec.underlying_instrument_id,
            strike_price=spec.strike_price,
            is_long_underlying=spec.is_long_underlying_on_exercise,
            perspective_party=perspective_party,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=spec.metadata,
        )

    # Standard cash settlement at expiry
    if spec.payoff is None:
        raise ValueError("Cash expiry settlement requires spec.payoff")
    cf = build_final_settlement_cashflow(
        cashflow_id=f"{spec.cashflow_id_prefix}-SETTLE",
        instrument_id=spec.instrument_id,
        currency=spec.currency,
        nominal_payer=spec.writer,
        nominal_receiver=spec.holder,
        expiry_date=ex_date,
        payment_date=spec.settlement_payment_date,
        payoff=spec.payoff,
        payoff_context=payoff_context,
        observations=observations,
        already_settled_variation=already_settled_variation,
        cashflow_type=CashFlowType.OPTION_SETTLEMENT,
        economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
        perspective_party=perspective_party if perspective_party is not None else spec.holder,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=spec.metadata,
    )
    return ExerciseSettlementOutcome(cashflows=(cf,), position_events=())


def build_option_rebate_cashflow(
    spec: OptionCashFlowSpec,
    *,
    event_status: ContingentEventStatus = ContingentEventStatus.PENDING,
    payment_date: date | None = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build a barrier-triggered or knock-out rebate :class:`CashFlow`."""
    if spec.rebate_amount is None:
        raise ValueError("OptionCashFlowSpec.rebate_amount is required to build a rebate cashflow")
    return build_contingent_cashflow(
        ContingentCashFlowSpec(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-REBATE"),
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.writer,
            receiver=spec.holder,
            event_name=spec.rebate_event_name or "BARRIER_REBATE_TRIGGER",
            payment_date=payment_date or spec.settlement_payment_date,
            fixed_amount=spec.rebate_amount,
            cashflow_type=CashFlowType.REBATE,
            economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=spec.metadata,
        ),
        event_status=event_status,
        perspective_party=perspective_party if perspective_party is not None else spec.holder,
    )


def build_option_strategy_cashflows(
    legs: Sequence[OptionCashFlowSpec],
    *,
    observations: Mapping[str, Any] | None = None,
    payoff_context: PayoffContext | None = None,
    perspective_party: PartyReference | str | None = None,
) -> OptionStrategyResult:
    """Compose premium, settlement, and position outcomes across multi-leg option strategies (e.g. collar, spreads)."""
    prems: list[CashFlow] = []
    settles: list[CashFlow] = []
    pos_events: list[PositionOutcomeEvent] = []

    for leg in legs:
        if leg.total_premium > Decimal("0") and leg.premium_style is not OptionPremiumStyle.FUTURES_STYLE:
            prems.extend(build_option_premium_cashflows(leg, perspective_party=perspective_party))
        if leg.payoff is not None or leg.outcome_kind is not ExerciseOutcomeKind.CASH:
            outcome = build_option_expiry_or_exercise(
                leg,
                observations=observations,
                payoff_context=payoff_context,
                perspective_party=perspective_party,
            )
            settles.extend(outcome.cashflows)
            pos_events.extend(outcome.position_events)

    return OptionStrategyResult(
        premium_cashflows=tuple(prems),
        settlement_cashflows=tuple(settles),
        position_events=tuple(pos_events),
    )
