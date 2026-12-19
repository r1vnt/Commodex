"""Multiple-exercise vanilla option payoff tracking exercise count and cumulative quantity bounds (Section 8.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..context import ExerciseDecision
from ..enums import EvaluationStatus, ExerciseTreatment, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_quotation_scale, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult, PayoffState
from .base import BaseVanillaPayoff, CashExerciseOutcome, VanillaExerciseOutcome, VanillaSettlementMethod
from .intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit

__all__ = (
    "MultiExerciseSlot",
    "MultiExercisePayoff",
)


@dataclass(frozen=True, slots=True)
class MultiExerciseSlot:
    """Single permitted exercise window referencing its applicable settlement price observation."""

    slot_id: str
    price_reference: str
    decision_id: str | None = None
    max_quantity: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "slot_id", _text(self.slot_id, "slot_id"))
        object.__setattr__(self, "price_reference", _text(self.price_reference, "price_reference"))
        if self.decision_id is not None:
            object.__setattr__(self, "decision_id", _text(self.decision_id, "decision_id"))
        if self.max_quantity is not None:
            mq = _exact_decimal(self.max_quantity, "max_quantity")
            if mq <= Decimal("0"):
                raise ValueError(f"MultiExerciseSlot.max_quantity must be > 0 (got {mq})")
            object.__setattr__(self, "max_quantity", mq)


@dataclass(frozen=True, kw_only=True)
class MultiExercisePayoff(BaseVanillaPayoff):
    """Multiple-exercise vanilla option enforcing ``max_exercises`` and cumulative ``max_total_quantity`` (Section 8.2)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PERIODIC,
            PayoffCapability.STATE_DEPENDENT,
            PayoffCapability.COMPOSITE,
        }
    )

    slots: tuple[MultiExerciseSlot, ...]
    strike_price: Decimal
    default_exercise_quantity: Decimal
    max_exercises: int
    max_total_quantity: Decimal
    min_exercise_quantity: Decimal = Decimal("0")
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.EXPLICIT

    def __post_init__(self) -> None:
        super().__post_init__()
        sl = tuple(self.slots)
        if not sl:
            raise ValueError("MultiExercisePayoff requires at least one MultiExerciseSlot")
        seen: set[str] = set()
        for item in sl:
            if not isinstance(item, MultiExerciseSlot):
                raise TypeError("All slots must be MultiExerciseSlot instances")
            if item.slot_id in seen:
                raise ValueError(f"Duplicate slot_id {item.slot_id!r}")
            seen.add(item.slot_id)
        object.__setattr__(self, "slots", sl)
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        dq = _exact_decimal(self.default_exercise_quantity, "default_exercise_quantity")
        if dq <= Decimal("0"):
            raise ValueError("default_exercise_quantity must be strictly positive")
        object.__setattr__(self, "default_exercise_quantity", dq)
        if isinstance(self.max_exercises, bool) or not isinstance(self.max_exercises, int) or self.max_exercises < 1:
            raise ValueError("max_exercises must be an int >= 1")
        mtq = _exact_decimal(self.max_total_quantity, "max_total_quantity")
        if mtq <= Decimal("0"):
            raise ValueError("max_total_quantity must be strictly positive")
        object.__setattr__(self, "max_total_quantity", mtq)
        mn = _exact_decimal(self.min_exercise_quantity, "min_exercise_quantity")
        if mn < Decimal("0") or mn > mtq:
            raise ValueError(f"min_exercise_quantity ({mn}) must lie in [0, {mtq}]")
        object.__setattr__(self, "min_exercise_quantity", mn)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:{slot.slot_id}:price",
                dependency_kind="observable",
                target_reference=slot.price_reference,
            )
            for slot in self.slots
        )

    def _get_decisions_map(self, context: Any) -> dict[str, ExerciseDecision]:
        if context is None:
            return {}
        decisions = getattr(context, "exercise_decisions", ())
        if not decisions and isinstance(context, Mapping):
            raw = context.get("exercise_decisions", ())
            decisions = raw if isinstance(raw, (tuple, list)) else ()
        return {d.decision_id: d for d in decisions if isinstance(d, ExerciseDecision)}

    def evaluate_outcomes(self, context: Any) -> tuple[VanillaExerciseOutcome | None, ...]:
        """Return typed outcomes per exercise slot in chronological order."""
        outcomes, _, _, _, _, _ = self._evaluate_all(context)
        return outcomes

    def evaluate_outcome(self, context: Any) -> VanillaExerciseOutcome | None:
        outcomes = self.evaluate_outcomes(context)
        for o in reversed(outcomes):
            if o is not None:
                return o
        return None

    def _evaluate_all(
        self, context: Any
    ) -> tuple[
        tuple[VanillaExerciseOutcome | None, ...],
        tuple[PayoffResult, ...],
        tuple[str, ...],
        int,
        Decimal,
        int,
    ]:
        mode = _extract_mode(context)
        dec_map = self._get_decisions_map(context)
        outcomes: list[VanillaExerciseOutcome | None] = []
        comp_results: list[PayoffResult] = []
        unresolved: list[str] = []
        used_exercises = 0
        used_quantity = Decimal("0")
        resolved_slots = 0

        for slot in self.slots:
            s_val, ok_s = resolve_linear_input(context, slot.price_reference, expected_unit=self.price_unit)
            if not ok_s or s_val is None:
                unresolved.append(slot.price_reference)
                outcomes.append(None)
                comp_results.append(
                    PayoffResult(
                        payoff_id=f"{self.payoff_id}:{slot.slot_id}",
                        status=EvaluationStatus.UNRESOLVED,
                        mode=mode,
                        value=None,
                        currency=self.currency,
                        unresolved_requirements=(slot.price_reference,),
                    )
                )
                continue

            self._validate_price_and_strike(s_val, self.strike_price)
            s_eff = apply_quotation_scale(s_val, self.quotation_scale)
            k_eff = apply_quotation_scale(self.strike_price, self.quotation_scale)
            if self.right is PayoffRight.CALL:
                raw_diff = s_eff - k_eff
                intr = call_intrinsic_per_unit(s_eff, k_eff)
            else:
                raw_diff = k_eff - s_eff
                intr = put_intrinsic_per_unit(s_eff, k_eff)

            dec_key = slot.decision_id or slot.slot_id
            dec = dec_map.get(dec_key)

            if self.exercise_treatment is ExerciseTreatment.EXPLICIT:
                if dec is None:
                    unresolved.append(f"exercise_decision:{dec_key}")
                    outcomes.append(None)
                    comp_results.append(
                        PayoffResult(
                            payoff_id=f"{self.payoff_id}:{slot.slot_id}",
                            status=EvaluationStatus.UNRESOLVED,
                            mode=mode,
                            value=None,
                            currency=self.currency,
                            unresolved_requirements=(f"exercise_decision:{dec_key}",),
                        )
                    )
                    continue
                wants_exercise = dec.exercised
                req_qty = dec.exercise_quantity if dec.exercise_quantity is not None else self.default_exercise_quantity
                reason = "explicit_exercise_confirmed" if wants_exercise else "explicit_not_exercised"
            else:
                # AUTOMATIC
                if dec is not None and not dec.exercised:
                    wants_exercise = False
                    req_qty = Decimal("0")
                    reason = "contrary_notice_do_not_exercise"
                elif self._is_in_the_money(raw_diff) and used_exercises < self.max_exercises and used_quantity < self.max_total_quantity:
                    wants_exercise = True
                    req_qty = (
                        dec.exercise_quantity
                        if (dec is not None and dec.exercise_quantity is not None)
                        else min(self.default_exercise_quantity, self.max_total_quantity - used_quantity)
                    )
                    reason = "automatic_itm_exercise"
                else:
                    wants_exercise = False
                    req_qty = Decimal("0")
                    reason = "not_exercised_or_rights_exhausted"

            if wants_exercise:
                if used_exercises >= self.max_exercises:
                    raise ValueError(
                        f"Exercise in slot {slot.slot_id!r} exceeds max_exercises ({self.max_exercises})"
                    )
                if req_qty < self.min_exercise_quantity:
                    raise ValueError(
                        f"Slot {slot.slot_id!r} exercise quantity ({req_qty}) < min_exercise_quantity ({self.min_exercise_quantity})"
                    )
                if slot.max_quantity is not None and req_qty > slot.max_quantity:
                    raise ValueError(
                        f"Slot {slot.slot_id!r} exercise quantity ({req_qty}) exceeds slot max_quantity ({slot.max_quantity})"
                    )
                if used_quantity + req_qty > self.max_total_quantity:
                    raise ValueError(
                        f"Cumulative exercised quantity ({used_quantity + req_qty}) exceeds max_total_quantity ({self.max_total_quantity})"
                    )
                used_exercises += 1
                used_quantity += req_qty

            resolved_slots += 1
            outcome = self._build_typed_outcome(
                exercised=wants_exercise,
                payoff_per_unit=intr,
                intrinsic_per_unit=intr,
                exercised_qty=(req_qty if wants_exercise else Decimal("0")) * self.contract_multiplier,
                strike_price=k_eff,
                settlement_price=s_eff,
                decision_id=dec.decision_id if dec else None,
                reason=reason,
            )
            outcomes.append(outcome)
            slot_res = self._outcome_to_payoff_result(outcome, mode=mode, reason=reason)
            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{slot.slot_id}",
                    status=slot_res.status,
                    outcome_type=slot_res.outcome_type,
                    mode=slot_res.mode,
                    value=slot_res.value,
                    quantity=slot_res.quantity,
                    currency=slot_res.currency,
                    unit=slot_res.unit,
                    diagnostics=slot_res.diagnostics,
                )
            )

        return (
            tuple(outcomes),
            tuple(comp_results),
            tuple(dict.fromkeys(unresolved)),
            used_exercises,
            used_quantity,
            resolved_slots,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        outcomes, comp_results, unresolved, used_ex, used_qty, resolved_slots = self._evaluate_all(context)

        if resolved_slots == len(self.slots):
            status = EvaluationStatus.COMPLETE
        elif resolved_slots > 0:
            status = EvaluationStatus.PARTIAL
        else:
            status = EvaluationStatus.UNRESOLVED

        is_cash = self.settlement_method is VanillaSettlementMethod.CASH
        total_cash: Decimal | None = None
        if is_cash and status is EvaluationStatus.COMPLETE:
            total_cash = sum(
                (o.total_payoff for o in outcomes if isinstance(o, CashExerciseOutcome)),
                Decimal("0"),
            )

        out_type = (
            PayoffOutcomeType.CASH
            if is_cash
            else (
                PayoffOutcomeType.QUANTITY
                if self.settlement_method is VanillaSettlementMethod.PHYSICAL
                else PayoffOutcomeType.POSITION_CREATION
            )
        )
        as_of = getattr(context, "effective_at", None) or datetime(1970, 1, 1, tzinfo=timezone.utc)
        state = PayoffState(
            state_id=f"{self.payoff_id}:state",
            as_of=as_of,
            step_index=resolved_slots,
            cumulative_quantity=used_qty,
            exercise_count=used_ex,
            values={
                "remaining_exercises": self.max_exercises - used_ex,
                "remaining_quantity": self.max_total_quantity - used_qty,
            },
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=status,
            outcome_type=out_type,
            mode=mode,
            value=total_cash,
            quantity=used_qty * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency if is_cash else self.quantity_unit,
            component_results=comp_results,
            resulting_state=state,
            unresolved_requirements=unresolved,
            diagnostics=(
                f"exercises_used={used_ex}/{self.max_exercises}",
                f"quantity_used={format(used_qty.normalize(), 'f')}/{format(self.max_total_quantity.normalize(), 'f')}",
            ),
        )
