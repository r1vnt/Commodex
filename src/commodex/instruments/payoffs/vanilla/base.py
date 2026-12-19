"""Shared vanilla option base, typed exercise outcomes, and exercise-vs-intrinsic separation (Section 8)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..context import ExerciseDecision
from ..enums import (
    BoundaryTreatment,
    EvaluationMode,
    EvaluationStatus,
    ExerciseTreatment,
    PayoffOutcomeType,
    PayoffRight,
)
from ..linear.base import (
    QuotationScale,
    RoundingConfig,
    _extract_mode,
    _normalize_ccy,
    apply_quotation_scale,
    apply_rounding,
    resolve_linear_input,
    validate_contract_multiplier,
)
from ..primitives.types import _exact_decimal
from ..types import PayoffResult

__all__ = (
    "VanillaSettlementMethod",
    "OptionPositionSide",
    "CashExerciseOutcome",
    "PhysicalExerciseOutcome",
    "FuturesExerciseOutcome",
    "SwapExerciseOutcome",
    "NoExerciseOutcome",
    "VanillaExerciseOutcome",
    "BaseVanillaPayoff",
)


class VanillaSettlementMethod(StrEnum):
    """Contractual settlement outcome produced upon valid exercise of a vanilla option (Section 8.2)."""

    CASH = "cash"
    PHYSICAL = "physical"
    FUTURES = "futures"
    SWAP = "swap"


class OptionPositionSide(StrEnum):
    """Reporting perspective: option holder (+1) or option writer (-1)."""

    HOLDER = "holder"
    WRITER = "writer"

    @property
    def sign(self) -> Decimal:
        return Decimal("1") if self is OptionPositionSide.HOLDER else Decimal("-1")


@dataclass(frozen=True, slots=True, kw_only=True)
class CashExerciseOutcome:
    """Typed cash-settlement outcome generated upon valid option exercise."""

    exercised: bool = True
    right: PayoffRight
    payoff_per_unit: Decimal
    total_payoff: Decimal
    gross_payoff: Decimal
    quantity: Decimal
    currency: str
    strike_price: Decimal
    settlement_price: Decimal
    intrinsic_per_unit: Decimal
    decision_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalExerciseOutcome:
    """Typed physical commodity delivery outcome (never silently converted to cash intrinsic value)."""

    exercised: bool = True
    right: PayoffRight
    action: str  # "BUY" (call holder / put writer) or "SELL" (put holder / call writer)
    commodity_reference: str
    quantity: Decimal
    quantity_unit: str | None
    strike_price: Decimal
    currency: str
    settlement_price: Decimal | None = None
    decision_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesExerciseOutcome:
    """Typed futures position-creation outcome generated when an option on futures is exercised."""

    exercised: bool = True
    right: PayoffRight
    position_direction: str  # "LONG" or "SHORT"
    underlying_instrument_ref: str
    contract_count: Decimal
    contract_multiplier: Decimal
    total_quantity: Decimal
    entry_strike_price: Decimal
    currency: str
    settlement_price: Decimal | None = None
    decision_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapExerciseOutcome:
    """Typed swap creation outcome generated when a commodity swaption is exercised."""

    exercised: bool = True
    right: PayoffRight
    fixed_leg_direction: str  # "PAY" (payer swaption / call) or "RECEIVE" (receiver swaption / put)
    floating_leg_direction: str
    underlying_swap_ref: str
    notional_quantity: Decimal
    fixed_strike_price: Decimal
    currency: str
    settlement_price: Decimal | None = None
    decision_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class NoExerciseOutcome:
    """Typed outcome recording that an option expired or remained unexercised (even if ITM)."""

    exercised: bool = False
    reason: str
    currency: str
    intrinsic_per_unit: Decimal | None = None
    intrinsic_total: Decimal | None = None
    decision_id: str | None = None


VanillaExerciseOutcome = (
    CashExerciseOutcome
    | PhysicalExerciseOutcome
    | FuturesExerciseOutcome
    | SwapExerciseOutcome
    | NoExerciseOutcome
)


def _extract_exercise_decision(context: Any) -> ExerciseDecision | None:
    if context is None:
        return None
    if hasattr(context, "get_exercise_decision") and callable(context.get_exercise_decision):
        return context.get_exercise_decision()
    if isinstance(context, Mapping):
        dec = context.get("exercise_decision")
        if isinstance(dec, ExerciseDecision):
            return dec
    return None


@dataclass(frozen=True, kw_only=True)
class BaseVanillaPayoff(NonLinearPayoff):
    """Common immutable base class for vanilla commodity option payoffs (Section 8).

    Strictly separates pure mathematical intrinsic value (Section 8.3) from
    contractual exercise outcomes (cash, physical, futures, or swap — Section 8.2).
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.NON_LINEAR, PayoffCapability.SCALAR, PayoffCapability.TERMINAL}
    )

    right: PayoffRight
    currency: str
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC
    boundary_treatment: BoundaryTreatment = BoundaryTreatment.STRICT
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    auto_exercise_threshold: Decimal = Decimal("0")
    allow_negative_prices: bool = True
    allow_negative_strikes: bool = True
    quotation_scale: QuotationScale | None = None
    rounding: RoundingConfig | None = None
    contract_multiplier: Decimal = Decimal("1")
    underlying_instrument_ref: str | None = None
    price_unit: str | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        r = self.right if isinstance(self.right, PayoffRight) else PayoffRight(str(self.right))
        if r not in (PayoffRight.CALL, PayoffRight.PUT):
            raise ValueError(f"Vanilla option right must be CALL or PUT (got {r!r})")
        object.__setattr__(self, "right", r)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        sm = (
            self.settlement_method
            if isinstance(self.settlement_method, VanillaSettlementMethod)
            else VanillaSettlementMethod(str(self.settlement_method))
        )
        object.__setattr__(self, "settlement_method", sm)
        et = (
            self.exercise_treatment
            if isinstance(self.exercise_treatment, ExerciseTreatment)
            else ExerciseTreatment(str(self.exercise_treatment))
        )
        if et is ExerciseTreatment.NOT_APPLICABLE:
            raise ValueError("Vanilla option requires EXPLICIT, AUTOMATIC, or CONDITIONAL exercise_treatment")
        object.__setattr__(self, "exercise_treatment", et)
        bt = (
            self.boundary_treatment
            if isinstance(self.boundary_treatment, BoundaryTreatment)
            else BoundaryTreatment(str(self.boundary_treatment))
        )
        object.__setattr__(self, "boundary_treatment", bt)
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
        thr = _exact_decimal(self.auto_exercise_threshold, "auto_exercise_threshold")
        if thr < Decimal("0"):
            raise ValueError(f"auto_exercise_threshold must be >= 0 (got {thr})")
        object.__setattr__(self, "auto_exercise_threshold", thr)
        if not isinstance(self.allow_negative_prices, bool):
            raise TypeError("allow_negative_prices must be a bool")
        if not isinstance(self.allow_negative_strikes, bool):
            raise TypeError("allow_negative_strikes must be a bool")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        if self.underlying_instrument_ref is not None:
            object.__setattr__(
                self, "underlying_instrument_ref", _text(self.underlying_instrument_ref, "underlying_instrument_ref")
            )
        if sm in (VanillaSettlementMethod.PHYSICAL, VanillaSettlementMethod.FUTURES, VanillaSettlementMethod.SWAP):
            if self.underlying_instrument_ref is None:
                raise ValueError(
                    f"settlement_method={sm.value!r} requires an explicit underlying_instrument_ref"
                )

    def _validate_price_and_strike(self, price: Decimal, strike: Decimal) -> None:
        if not self.allow_negative_prices and price < Decimal("0"):
            raise ValueError(f"Negative settlement price ({price}) disallowed when allow_negative_prices=False")
        if not self.allow_negative_strikes and strike < Decimal("0"):
            raise ValueError(f"Negative strike price ({strike}) disallowed when allow_negative_strikes=False")

    def _is_in_the_money(self, raw_diff: Decimal) -> bool:
        if self.boundary_treatment is BoundaryTreatment.STRICT:
            return raw_diff > self.auto_exercise_threshold
        return raw_diff >= self.auto_exercise_threshold

    def _resolve_exercise_gate(
        self,
        context: Any,
        *,
        raw_diff: Decimal,
        contractual_quantity: Decimal,
    ) -> tuple[bool | None, Decimal, str | None, str]:
        """Determine whether contractual exercise occurred without conflating intrinsic value with exercise (Section 8.3).

        Returns ``(exercised_or_None_if_unresolved, exercised_quantity, decision_id, reason)``.
        """
        decision = _extract_exercise_decision(context)
        itm = self._is_in_the_money(raw_diff)

        if self.exercise_treatment is ExerciseTreatment.EXPLICIT:
            if decision is None:
                return None, Decimal("0"), None, "explicit_exercise_decision_required"
            if not decision.exercised:
                return False, Decimal("0"), decision.decision_id, "explicit_not_exercised"
            qty = decision.exercise_quantity if decision.exercise_quantity is not None else contractual_quantity
            if qty <= Decimal("0") or qty > contractual_quantity:
                raise ValueError(
                    f"Exercise quantity ({qty}) must lie in (0, {contractual_quantity}]"
                )
            return True, qty, decision.decision_id, "explicit_exercise_confirmed"

        if self.exercise_treatment is ExerciseTreatment.AUTOMATIC:
            # Explicit contrary notice ("do not exercise") overrides automatic exercise
            if decision is not None and not decision.exercised:
                return False, Decimal("0"), decision.decision_id, "contrary_notice_do_not_exercise"
            if decision is not None and decision.exercised:
                qty = decision.exercise_quantity if decision.exercise_quantity is not None else contractual_quantity
                if qty <= Decimal("0") or qty > contractual_quantity:
                    raise ValueError(f"Exercise quantity ({qty}) must lie in (0, {contractual_quantity}]")
                return True, qty, decision.decision_id, "explicit_exercise_confirmed"
            if itm:
                return True, contractual_quantity, None, "automatic_itm_exercise"
            return False, Decimal("0"), None, "expired_out_of_the_money"

        # ExerciseTreatment.CONDITIONAL: requires BOTH ITM and explicit confirmation
        if not itm:
            return False, Decimal("0"), (decision.decision_id if decision else None), "condition_not_met_otm"
        if decision is None:
            return None, Decimal("0"), None, "conditional_exercise_confirmation_required"
        if not decision.exercised:
            return False, Decimal("0"), decision.decision_id, "conditional_not_exercised"
        qty = decision.exercise_quantity if decision.exercise_quantity is not None else contractual_quantity
        if qty <= Decimal("0") or qty > contractual_quantity:
            raise ValueError(f"Exercise quantity ({qty}) must lie in (0, {contractual_quantity}]")
        return True, qty, decision.decision_id, "conditional_exercise_confirmed"

    def _build_typed_outcome(
        self,
        *,
        exercised: bool,
        payoff_per_unit: Decimal,
        intrinsic_per_unit: Decimal,
        exercised_qty: Decimal,
        strike_price: Decimal,
        settlement_price: Decimal,
        decision_id: str | None,
        reason: str,
    ) -> VanillaExerciseOutcome:
        if not exercised:
            return NoExerciseOutcome(
                exercised=False,
                reason=reason,
                currency=self.currency,
                intrinsic_per_unit=intrinsic_per_unit,
                intrinsic_total=intrinsic_per_unit * exercised_qty,
                decision_id=decision_id,
            )

        if self.settlement_method is VanillaSettlementMethod.CASH:
            gross = payoff_per_unit * exercised_qty
            signed = gross * self.position_side.sign
            signed_r = apply_rounding(signed, self.rounding, unit=self.currency)
            gross_r = abs(signed_r)
            return CashExerciseOutcome(
                exercised=True,
                right=self.right,
                payoff_per_unit=payoff_per_unit,
                total_payoff=signed_r,
                gross_payoff=gross_r,
                quantity=exercised_qty,
                currency=self.currency,
                strike_price=strike_price,
                settlement_price=settlement_price,
                intrinsic_per_unit=intrinsic_per_unit,
                decision_id=decision_id,
            )

        assert self.underlying_instrument_ref is not None
        is_holder = self.position_side is OptionPositionSide.HOLDER
        is_call = self.right is PayoffRight.CALL

        if self.settlement_method is VanillaSettlementMethod.PHYSICAL:
            # Call holder buys physical commodity; put holder sells; reversed for writer
            action = "BUY" if (is_call == is_holder) else "SELL"
            return PhysicalExerciseOutcome(
                exercised=True,
                right=self.right,
                action=action,
                commodity_reference=self.underlying_instrument_ref,
                quantity=exercised_qty,
                quantity_unit=self.quantity_unit,
                strike_price=strike_price,
                currency=self.currency,
                settlement_price=settlement_price,
                decision_id=decision_id,
            )

        if self.settlement_method is VanillaSettlementMethod.FUTURES:
            pos_dir = "LONG" if (is_call == is_holder) else "SHORT"
            contract_count = exercised_qty / self.contract_multiplier
            return FuturesExerciseOutcome(
                exercised=True,
                right=self.right,
                position_direction=pos_dir,
                underlying_instrument_ref=self.underlying_instrument_ref,
                contract_count=contract_count,
                contract_multiplier=self.contract_multiplier,
                total_quantity=exercised_qty,
                entry_strike_price=strike_price,
                currency=self.currency,
                settlement_price=settlement_price,
                decision_id=decision_id,
            )

        # VanillaSettlementMethod.SWAP
        fixed_dir = "PAY" if (is_call == is_holder) else "RECEIVE"
        floating_dir = "RECEIVE" if fixed_dir == "PAY" else "PAY"
        return SwapExerciseOutcome(
            exercised=True,
            right=self.right,
            fixed_leg_direction=fixed_dir,
            floating_leg_direction=floating_dir,
            underlying_swap_ref=self.underlying_instrument_ref,
            notional_quantity=exercised_qty,
            fixed_strike_price=strike_price,
            currency=self.currency,
            settlement_price=settlement_price,
            decision_id=decision_id,
        )

    def _outcome_to_payoff_result(
        self,
        outcome: VanillaExerciseOutcome,
        *,
        mode: EvaluationMode,
        reason: str,
        extra_diagnostics: tuple[str, ...] = (),
    ) -> PayoffResult:
        diag = [f"exercise_reason={reason}", *extra_diagnostics]

        if isinstance(outcome, NoExerciseOutcome):
            if outcome.intrinsic_per_unit is not None:
                diag.append(f"intrinsic_per_unit={format(outcome.intrinsic_per_unit.normalize(), 'f')}")
            out_type = (
                PayoffOutcomeType.CASH
                if self.settlement_method is VanillaSettlementMethod.CASH
                else (
                    PayoffOutcomeType.QUANTITY
                    if self.settlement_method is VanillaSettlementMethod.PHYSICAL
                    else PayoffOutcomeType.POSITION_CREATION
                )
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=out_type,
                mode=mode,
                value=Decimal("0") if out_type is PayoffOutcomeType.CASH else None,
                quantity=Decimal("0"),
                currency=self.currency,
                unit=self.currency if out_type is PayoffOutcomeType.CASH else self.quantity_unit,
                diagnostics=tuple(diag),
            )

        if isinstance(outcome, CashExerciseOutcome):
            diag.append(f"payoff_per_unit={format(outcome.payoff_per_unit.normalize(), 'f')}")
            diag.append(f"gross_payoff={format(outcome.gross_payoff.normalize(), 'f')}")
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=mode,
                value=outcome.total_payoff,
                quantity=outcome.quantity,
                currency=outcome.currency,
                unit=outcome.currency,
                diagnostics=tuple(diag),
            )

        if isinstance(outcome, PhysicalExerciseOutcome):
            diag.extend(
                [
                    "settlement_type=physical",
                    f"action={outcome.action}",
                    f"commodity_reference={outcome.commodity_reference}",
                    f"strike_price={format(outcome.strike_price.normalize(), 'f')}",
                ]
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=mode,
                value=None,  # Physical exercise MUST NOT automatically pay cash intrinsic value!
                quantity=outcome.quantity,
                currency=outcome.currency,
                unit=outcome.quantity_unit,
                diagnostics=tuple(diag),
            )

        if isinstance(outcome, FuturesExerciseOutcome):
            diag.extend(
                [
                    "settlement_type=futures",
                    f"position_direction={outcome.position_direction}",
                    f"underlying_instrument_ref={outcome.underlying_instrument_ref}",
                    f"contract_count={format(outcome.contract_count.normalize(), 'f')}",
                    f"entry_strike_price={format(outcome.entry_strike_price.normalize(), 'f')}",
                ]
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.POSITION_CREATION,
                mode=mode,
                value=None,  # Futures exercise creates a typed futures position, not cash!
                quantity=outcome.total_quantity,
                currency=outcome.currency,
                unit=self.quantity_unit,
                diagnostics=tuple(diag),
            )

        # SwapExerciseOutcome
        diag.extend(
            [
                "settlement_type=swap",
                f"fixed_leg_direction={outcome.fixed_leg_direction}",
                f"floating_leg_direction={outcome.floating_leg_direction}",
                f"underlying_swap_ref={outcome.underlying_swap_ref}",
                f"fixed_strike_price={format(outcome.fixed_strike_price.normalize(), 'f')}",
            ]
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.POSITION_CREATION,
            mode=mode,
            value=None,  # Swap exercise creates a typed swap contract, not cash!
            quantity=outcome.notional_quantity,
            currency=outcome.currency,
            unit=self.quantity_unit,
            diagnostics=tuple(diag),
        )

    def evaluate_outcome(self, context: Any) -> VanillaExerciseOutcome | None:
        """Evaluate and return the typed contractual :class:`VanillaExerciseOutcome` (or None if unresolved)."""
        raise NotImplementedError
