"""Shared immutable strategy base composing real vanilla and linear payoff legs (Section 29).

Composes standard option and linear legs WITHOUT reimplementing option or linear mathematics,
and preserves every constituent leg's identity, lifecycle, and settlement specification.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability, PayoffProtocol
from ..enums import EvaluationStatus, ExerciseTreatment, PayoffOutcomeType
from ..linear.base import (
    LinearDirection,
    RoundingConfig,
    _extract_mode,
    _normalize_ccy,
    apply_rounding,
    validate_contract_multiplier,
)
from ..linear.floating import FloatingPayoff
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod
from ..vanilla.call import CallPayoff
from ..vanilla.put import PutPayoff

__all__ = (
    "StrategySide",
    "StrategyLeg",
    "make_call_leg",
    "make_put_leg",
    "make_underlying_floating_leg",
    "BaseStrategyPayoff",
)

_ZERO = Decimal("0")


class StrategySide(StrEnum):
    """Overall directional perspective of a multi-leg strategy (+1 long / -1 short)."""

    LONG = "long"
    SHORT = "short"

    @property
    def sign(self) -> Decimal:
        return Decimal("1") if self is StrategySide.LONG else Decimal("-1")


@dataclass(frozen=True, slots=True, kw_only=True)
class StrategyLeg:
    """Single preserved constituent leg of a multi-leg strategy."""

    leg_id: str
    role: str
    payoff: PayoffProtocol
    weight: Decimal = Decimal("1")
    lifecycle_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "role", _text(self.role, "role"))
        object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))
        if self.lifecycle_reference is not None:
            object.__setattr__(self, "lifecycle_reference", _text(self.lifecycle_reference, "lifecycle_reference"))


def make_call_leg(
    *,
    payoff_id: str,
    leg_id: str,
    role: str,
    currency: str,
    reference_price_key: str,
    strike_price: Decimal,
    quantity: Decimal,
    position_side: OptionPositionSide,
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH,
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC,
    allow_negative_strikes: bool = True,
) -> StrategyLeg:
    """Construct a preserved :class:`CallPayoff` leg inside a strategy."""
    return StrategyLeg(
        leg_id=leg_id,
        role=role,
        payoff=CallPayoff(
            payoff_id=f"{payoff_id}:{leg_id}",
            currency=currency,
            reference_price_key=reference_price_key,
            strike_price=strike_price,
            quantity=quantity,
            position_side=position_side,
            settlement_method=settlement_method,
            exercise_treatment=exercise_treatment,
            allow_negative_strikes=allow_negative_strikes,
        ),
    )


def make_put_leg(
    *,
    payoff_id: str,
    leg_id: str,
    role: str,
    currency: str,
    reference_price_key: str,
    strike_price: Decimal,
    quantity: Decimal,
    position_side: OptionPositionSide,
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH,
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC,
    allow_negative_strikes: bool = True,
) -> StrategyLeg:
    """Construct a preserved :class:`PutPayoff` leg inside a strategy."""
    return StrategyLeg(
        leg_id=leg_id,
        role=role,
        payoff=PutPayoff(
            payoff_id=f"{payoff_id}:{leg_id}",
            currency=currency,
            reference_price_key=reference_price_key,
            strike_price=strike_price,
            quantity=quantity,
            position_side=position_side,
            settlement_method=settlement_method,
            exercise_treatment=exercise_treatment,
            allow_negative_strikes=allow_negative_strikes,
        ),
    )


def make_underlying_floating_leg(
    *,
    payoff_id: str,
    leg_id: str,
    role: str,
    currency: str,
    reference_price_key: str,
    quantity: Decimal,
    sign: Decimal = Decimal("1"),
) -> StrategyLeg:
    """Construct a preserved underlying commodity floating leg ``sign * Q * S``."""
    s = _exact_decimal(sign, "sign")
    if s == _ZERO:
        raise ValueError("sign must be non-zero")
    direction = LinearDirection.LONG if s > _ZERO else LinearDirection.SHORT
    return StrategyLeg(
        leg_id=leg_id,
        role=role,
        weight=abs(s),
        payoff=FloatingPayoff(
            payoff_id=f"{payoff_id}:{leg_id}",
            currency=currency,
            reference_price_key=reference_price_key,
            quantity=quantity,
            direction=direction,
        ),
    )


@dataclass(frozen=True, kw_only=True)
class BaseStrategyPayoff(NonLinearPayoff):
    """Common immutable base for all multi-leg option and commodity hedging strategies (Section 29).

    Every strategy preserves its constituent :class:`StrategyLeg` objects and delegates evaluation
    to each leg without reimplementing option or linear mathematics.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.COMPOSITE, PayoffCapability.SCALAR}
    )

    currency: str
    legs: tuple[StrategyLeg, ...] = ()
    strategy_side: StrategySide = StrategySide.LONG
    contract_multiplier: Decimal = Decimal("1")
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        ls = tuple(self.legs)
        if not ls:
            raise ValueError(f"{type(self).__name__} must preserve at least one StrategyLeg")
        seen: set[str] = set()
        for leg in ls:
            if not isinstance(leg, StrategyLeg):
                raise TypeError("legs must contain StrategyLeg instances")
            if leg.leg_id in seen:
                raise ValueError(f"Duplicate strategy leg_id {leg.leg_id!r}")
            seen.add(leg.leg_id)
        object.__setattr__(self, "legs", ls)
        ss = self.strategy_side if isinstance(self.strategy_side, StrategySide) else StrategySide(str(self.strategy_side))
        object.__setattr__(self, "strategy_side", ss)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_legs(self) -> tuple[StrategyLeg, ...]:
        return self.legs

    def get_leg(self, leg_id: str) -> StrategyLeg:
        for leg in self.legs:
            if leg.leg_id == leg_id:
                return leg
        raise KeyError(f"Strategy leg {leg_id!r} not found in {self.payoff_id!r}")

    def get_underlying_references(self) -> tuple[str, ...]:
        refs: list[str] = []
        for leg in self.legs:
            if hasattr(leg.payoff, "get_underlying_references"):
                refs.extend(leg.payoff.get_underlying_references())
            elif hasattr(leg.payoff, "reference_price_key"):
                refs.append(getattr(leg.payoff, "reference_price_key"))
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for leg in self.legs:
            deps.extend(leg.payoff.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp_results: list[PayoffResult] = []
        unresolved: list[str] = []
        total = _ZERO
        realised = 0
        has_non_cash = False

        for leg in self.legs:
            r = leg.payoff.evaluate(context)
            comp_results.append(r)
            if r.outcome_type is not PayoffOutcomeType.CASH:
                has_non_cash = True
            if r.status is EvaluationStatus.COMPLETE and r.value is not None:
                total += leg.weight * r.value
                realised += 1
            elif r.status is EvaluationStatus.COMPLETE and r.value is None:
                realised += 1
            else:
                unresolved.extend(r.unresolved_requirements)

        outcome = PayoffOutcomeType.COMPOSITE if has_non_cash else PayoffOutcomeType.CASH
        if unresolved:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=outcome,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(unresolved)),
                component_results=tuple(comp_results),
            )

        signed = apply_rounding(
            total * self.contract_multiplier * self.strategy_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=outcome,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            diagnostics=(
                f"strategy={type(self).__name__}",
                f"leg_count={len(self.legs)}",
                f"strategy_side={self.strategy_side.value}",
            ),
        )
