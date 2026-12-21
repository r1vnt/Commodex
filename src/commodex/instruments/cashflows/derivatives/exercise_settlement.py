"""Derivative exercise settlement separating cash exercise from exercise into futures/swap/physical positions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow

__all__ = (
    "ExerciseOutcomeKind",
    "PositionOutcomeEvent",
    "ExerciseSettlementOutcome",
    "build_exercise_settlement",
)


class ExerciseOutcomeKind(StrEnum):
    """Contractual settlement result upon exercising an option or swaption."""

    CASH = "cash"
    INTO_FUTURES_POSITION = "into_futures_position"
    INTO_SWAP_POSITION = "into_swap_position"
    PHYSICAL_DELIVERY = "physical_delivery"


@dataclass(frozen=True, slots=True, kw_only=True)
class PositionOutcomeEvent:
    """Non-cash position or lifecycle outcome created when exercising into futures, swaps, or physical delivery."""

    event_id: str
    outcome_kind: ExerciseOutcomeKind
    underlying_instrument_id: InstrumentId
    holder: PartyReference
    counterparty: PartyReference
    exercise_date: date
    exercised_quantity: Decimal
    strike_price: Decimal | None = None
    is_long_underlying: bool = True
    notes: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _text(self.event_id, "event_id"))
        ok = (
            self.outcome_kind
            if isinstance(self.outcome_kind, ExerciseOutcomeKind)
            else ExerciseOutcomeKind(str(self.outcome_kind))
        )
        object.__setattr__(self, "outcome_kind", ok)
        uid = (
            self.underlying_instrument_id
            if isinstance(self.underlying_instrument_id, InstrumentId)
            else InstrumentId(str(self.underlying_instrument_id))
        )
        object.__setattr__(self, "underlying_instrument_id", uid)
        q = _exact_decimal(self.exercised_quantity, "exercised_quantity")
        if q <= Decimal("0"):
            raise ValueError(f"exercised_quantity must be > 0 (got {q})")
        object.__setattr__(self, "exercised_quantity", q)
        if self.strike_price is not None:
            object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseSettlementOutcome:
    """Combined monetary and position outcomes produced by an option exercise event."""

    cashflows: tuple[CashFlow, ...] = ()
    position_events: tuple[PositionOutcomeEvent, ...] = ()


def build_exercise_settlement(
    *,
    cashflow_id: CashFlowId | str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    holder: PartyReference,
    writer: PartyReference,
    exercise_date: date,
    payment_date: date | None,
    outcome_kind: ExerciseOutcomeKind = ExerciseOutcomeKind.CASH,
    payoff: PayoffProtocol | None = None,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    exercised_fraction: Decimal = Decimal("1"),
    exercised_quantity: Decimal | None = None,
    underlying_instrument_id: InstrumentId | str | None = None,
    strike_price: Decimal | None = None,
    is_long_underlying: bool = True,
    perspective_party: PartyReference | str | None = None,
    leg_id: LegId | str | None = None,
    obligation_id: ObligationId | str | None = None,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
    metadata: CashFlowMetadata | None = None,
) -> ExerciseSettlementOutcome:
    """Resolve option exercise into either cash settlement or a position/lifecycle outcome.

    Crucially, ``INTO_FUTURES_POSITION`` and ``INTO_SWAP_POSITION`` create a
    :class:`PositionOutcomeEvent` and do NOT automatically emit an equivalent cash payoff.
    """
    ok = outcome_kind if isinstance(outcome_kind, ExerciseOutcomeKind) else ExerciseOutcomeKind(str(outcome_kind))
    frac = _exact_decimal(exercised_fraction, "exercised_fraction")
    if frac <= Decimal("0") or frac > Decimal("1"):
        raise ValueError(f"exercised_fraction must lie in (0, 1] (got {frac})")

    if ok in (ExerciseOutcomeKind.INTO_FUTURES_POSITION, ExerciseOutcomeKind.INTO_SWAP_POSITION):
        if underlying_instrument_id is None:
            raise ValueError(f"{ok.value} requires underlying_instrument_id")
        qty = _exact_decimal(exercised_quantity, "exercised_quantity") if exercised_quantity is not None else frac
        pos_event = PositionOutcomeEvent(
            event_id=f"POS-{cashflow_id}",
            outcome_kind=ok,
            underlying_instrument_id=InstrumentId(str(underlying_instrument_id)),
            holder=holder,
            counterparty=writer,
            exercise_date=exercise_date,
            exercised_quantity=qty,
            strike_price=strike_price,
            is_long_underlying=is_long_underlying,
            notes="Exercise creates underlying position; no automatic cash payoff generated",
        )
        return ExerciseSettlementOutcome(cashflows=(), position_events=(pos_event,))

    if ok is ExerciseOutcomeKind.PHYSICAL_DELIVERY:
        if exercised_quantity is None or strike_price is None:
            raise ValueError("ExerciseOutcomeKind.PHYSICAL_DELIVERY requires exercised_quantity and strike_price")
        qty = _exact_decimal(exercised_quantity, "exercised_quantity")
        strike = _exact_decimal(strike_price, "strike_price")
        # Buyer of commodity pays strike * qty; seller of commodity receives strike * qty
        payer, receiver = (holder, writer) if is_long_underlying else (writer, holder)
        from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow

        cf = build_fixed_cashflow(
            FixedCashFlowSpec(
                cashflow_id=cashflow_id,
                instrument_id=instrument_id,
                currency=currency,
                payer=payer,
                receiver=receiver,
                payment_date=payment_date,
                determination_date=exercise_date,
                fixed_price=strike,
                quantity=qty,
                cashflow_type=CashFlowType.DELIVERY_PAYMENT,
                economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
                leg_id=leg_id,
                obligation_id=obligation_id,
                precision_policy=precision_policy,
                provenance=provenance,
                metadata=metadata or CashFlowMetadata(),
            ),
            perspective_party=perspective_party if perspective_party is not None else holder,
        )
        pos_event = PositionOutcomeEvent(
            event_id=f"DELIV-{cashflow_id}",
            outcome_kind=ok,
            underlying_instrument_id=InstrumentId(str(underlying_instrument_id or instrument_id)),
            holder=holder,
            counterparty=writer,
            exercise_date=exercise_date,
            exercised_quantity=qty,
            strike_price=strike,
            is_long_underlying=is_long_underlying,
            notes="Physical commodity delivery obligation created separately from monetary consideration",
        )
        return ExerciseSettlementOutcome(cashflows=(cf,), position_events=(pos_event,))

    # CASH settlement upon exercise
    if payoff is None:
        raise ValueError("Cash exercise settlement requires payoff implementing PayoffProtocol")
    ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=observations)
    res = payoff.evaluate(ctx)
    if frac != Decimal("1") and res.value is not None:
        from dataclasses import replace

        res = replace(res, value=res.value * frac)

    cf = resolve_payoff_result_to_cashflow(
        res,
        cashflow_id=cashflow_id,
        instrument_id=instrument_id,
        cashflow_type=CashFlowType.EXERCISE_SETTLEMENT,
        currency=currency,
        payment_date=payment_date,
        nominal_payer=writer,
        nominal_receiver=holder,
        perspective_party=perspective_party if perspective_party is not None else holder,
        determination_date=exercise_date,
        leg_id=leg_id,
        obligation_id=obligation_id,
        economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
        precision_policy=precision_policy,
        provenance=provenance,
        metadata=metadata,
        known_inputs={**(dict(observations or {})), "exercised_fraction": frac},
    )
    return ExerciseSettlementOutcome(cashflows=(cf,), position_events=())
