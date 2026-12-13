"""Staged exact-decimal rounding conventions and configurable order of operations.

Commodity settlement contracts frequently specify rounding at distinct stages
(market quotation tick sizes, individual fixings, averaged settlement prices,
physical quantities, quality measurements, differentials, FX rates, cash
obligations, and final invoices). Because rounding is non-linear, the order in
which stages are applied—such as rounding individual observations before
averaging versus averaging first and rounding the final price—can change the
contractual result.

All monetary and contractual rounding in this module uses exact :class:`Decimal`
values (and exact :class:`Fraction` intermediates) and rejects binary ``float``
inputs.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from typing import cast

from ..enums import RoundingMode

__all__ = [
    "AveragedRoundingResult",
    "AveragingRoundingOrder",
    "RoundingPipelineResult",
    "RoundingSchedule",
    "RoundingStage",
    "RoundingStepResult",
    "StageRoundingRule",
    "round_and_average",
    "round_decimal",
    "round_monetary",
    "round_to_tick",
]


class RoundingStage(StrEnum):
    """Distinct contractual stages where settlement rounding may be specified."""

    MARKET_QUOTATION = "market_quotation"
    """Tick-size precision of a market quotation."""

    INDIVIDUAL_FIXING = "individual_fixing"
    """Published precision of an individual benchmark fixing."""

    AVERAGE_SETTLEMENT_PRICE = "average_settlement_price"
    """Contractual settlement precision of an averaged price."""

    PHYSICAL_QUANTITY = "physical_quantity"
    """Contractual physical delivery measurement precision."""

    QUALITY_MEASUREMENT = "quality_measurement"
    """Specification precision of a quality/assay measurement."""

    DIFFERENTIAL = "differential"
    """Contractual price adjustment or differential precision."""

    FX_RATE = "fx_rate"
    """Currency conversion FX rate precision."""

    CASH_OBLIGATION = "cash_obligation"
    """Currency minor-unit precision for a cash obligation."""

    FINAL_INVOICE = "final_invoice"
    """Contractual monetary precision of a final commercial invoice."""


class AveragingRoundingOrder(StrEnum):
    """Order of operations between observation-level rounding and averaging."""

    AVERAGE_THEN_ROUND = "average_then_round"
    """Average unrounded observations first, then round the final average."""

    ROUND_OBSERVATIONS_THEN_AVERAGE = "round_observations_then_average"
    """Round each individual observation before averaging (no final average rounding)."""

    ROUND_BOTH = "round_both"
    """Round each individual observation before averaging and round the final average."""


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int (binary float is not permitted)")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _round_fraction_to_int(q: Fraction, mode: RoundingMode) -> int:
    """Round an exact rational ``q`` to an integer under ``mode`` without float drift."""
    if q.denominator == 1:
        return q.numerator
    if mode is RoundingMode.FLOOR:
        return math.floor(q)
    if mode is RoundingMode.CEILING:
        return math.ceil(q)
    if mode is RoundingMode.TOWARDS_ZERO:
        return int(q)

    # Distance from floor/truncation for tie-breaking modes
    sign = -1 if q < 0 else 1
    abs_q = abs(q)
    whole, rem = divmod(abs_q.numerator, abs_q.denominator)
    twice_rem = 2 * rem
    denom = abs_q.denominator

    if twice_rem < denom:
        rounded_abs = whole
    elif twice_rem > denom:
        rounded_abs = whole + 1
    else:
        # Exact tie (.5)
        if mode is RoundingMode.HALF_UP:
            rounded_abs = whole + 1
        else:
            # RoundingMode.HALF_EVEN
            rounded_abs = whole + 1 if whole % 2 == 1 else whole
    return sign * rounded_abs


def round_to_tick(
    value: Decimal | int,
    tick_size: Decimal | int,
    *,
    mode: RoundingMode | str = RoundingMode.HALF_UP,
) -> Decimal:
    """Round ``value`` to an exact multiple of ``tick_size`` using ``Decimal`` and ``Fraction``."""
    val = _decimal(value, "value")
    tick = _decimal(tick_size, "tick_size", allow_negative=False, allow_zero=False)
    rounding_mode = RoundingMode(mode)
    k = _round_fraction_to_int(Fraction(val) / Fraction(tick), rounding_mode)
    return Decimal(k) * tick


def round_decimal(
    value: Decimal | int,
    *,
    mode: RoundingMode | str = RoundingMode.HALF_UP,
    decimal_places: int | None = None,
    increment: Decimal | int | None = None,
) -> Decimal:
    """Round ``value`` by either ``decimal_places`` or exact ``increment`` (tick size)."""
    val = _decimal(value, "value")
    rounding_mode = RoundingMode(mode)
    if (decimal_places is None) == (increment is None):
        raise ValueError("Specify exactly one of decimal_places or increment")
    if decimal_places is not None:
        places = _exact_int(decimal_places, "decimal_places", allow_negative=False)
        quantum = Decimal(1) if places == 0 else Decimal(1).scaleb(-places)
        return val.quantize(quantum, rounding=rounding_mode.decimal_rounding)
    assert increment is not None
    return round_to_tick(val, increment, mode=rounding_mode)


def round_monetary(
    value: Decimal | int,
    *,
    minor_units: int = 2,
    mode: RoundingMode | str = RoundingMode.HALF_UP,
) -> Decimal:
    """Round a monetary amount to exact currency minor units using :class:`Decimal`."""
    return round_decimal(value, mode=mode, decimal_places=minor_units)


@dataclass(frozen=True, slots=True)
class StageRoundingRule:
    """Rounding rule bound to a specific :class:`RoundingStage`."""

    stage: RoundingStage | str
    mode: RoundingMode | str = RoundingMode.HALF_UP
    decimal_places: int | None = None
    increment: Decimal | int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", RoundingStage(self.stage))
        object.__setattr__(self, "mode", RoundingMode(self.mode))
        if (self.decimal_places is None) == (self.increment is None):
            raise ValueError("StageRoundingRule requires exactly one of decimal_places or increment")
        if self.decimal_places is not None:
            _exact_int(self.decimal_places, "decimal_places", allow_negative=False)
        if self.increment is not None:
            object.__setattr__(
                self,
                "increment",
                _decimal(self.increment, "increment", allow_negative=False, allow_zero=False),
            )

    def apply(self, value: Decimal | int) -> Decimal:
        """Apply this stage's rounding rule to ``value``."""
        return round_decimal(
            value,
            mode=self.mode,
            decimal_places=self.decimal_places,
            increment=self.increment,
        )


@dataclass(frozen=True, slots=True)
class RoundingStepResult:
    """Audit record for a single rounding stage application."""

    stage: RoundingStage
    input_value: Decimal
    output_value: Decimal
    residual: Decimal
    applied: bool
    mode: RoundingMode | None = None


@dataclass(frozen=True, slots=True)
class RoundingPipelineResult:
    """Audit record for a sequence of staged rounding operations."""

    input_value: Decimal
    output_value: Decimal
    total_residual: Decimal
    steps: tuple[RoundingStepResult, ...]


@dataclass(frozen=True, slots=True)
class AveragedRoundingResult:
    """Result of averaging observations under an explicit :class:`AveragingRoundingOrder`."""

    value: Decimal
    unrounded_average: Decimal
    observations_used: tuple[Decimal, ...]
    order: AveragingRoundingOrder
    residual: Decimal


@dataclass(frozen=True, slots=True)
class RoundingSchedule:
    """Ordered collection of stage rounding rules and averaging order of operations."""

    rules: Iterable[StageRoundingRule] = ()
    averaging_order: AveragingRoundingOrder | str = AveragingRoundingOrder.AVERAGE_THEN_ROUND
    description: str = ""

    def __post_init__(self) -> None:
        rule_tuple = tuple(self.rules)
        if not all(isinstance(rule, StageRoundingRule) for rule in rule_tuple):
            raise TypeError("rules must contain StageRoundingRule instances")
        seen: set[RoundingStage] = set()
        for rule in rule_tuple:
            stage = cast(RoundingStage, rule.stage)
            if stage in seen:
                raise ValueError(f"Duplicate rounding rule for stage {stage.value!r}")
            seen.add(stage)
        object.__setattr__(self, "rules", rule_tuple)
        object.__setattr__(self, "averaging_order", AveragingRoundingOrder(self.averaging_order))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    @property
    def stage_order(self) -> tuple[RoundingStage, ...]:
        """Return configured stages in their declared order of operations."""
        return tuple(cast(RoundingStage, rule.stage) for rule in self.rules)

    def rule_for(self, stage: RoundingStage | str) -> StageRoundingRule | None:
        """Return the :class:`StageRoundingRule` for ``stage``, or ``None`` if unconfigured."""
        target = RoundingStage(stage)
        for rule in self.rules:
            if rule.stage is target:
                return rule
        return None

    def has_stage(self, stage: RoundingStage | str) -> bool:
        """Return whether ``stage`` has an explicit rounding rule in this schedule."""
        return self.rule_for(stage) is not None

    def round_stage(self, stage: RoundingStage | str, value: Decimal | int) -> RoundingStepResult:
        """Round ``value`` using the rule for ``stage``, or pass through unrounded if unconfigured."""
        target = RoundingStage(stage)
        val = _decimal(value, "value")
        rule = self.rule_for(target)
        if rule is None:
            return RoundingStepResult(
                stage=target,
                input_value=val,
                output_value=val,
                residual=Decimal(0),
                applied=False,
                mode=None,
            )
        out = rule.apply(val)
        return RoundingStepResult(
            stage=target,
            input_value=val,
            output_value=out,
            residual=out - val,
            applied=True,
            mode=cast(RoundingMode, rule.mode),
        )

    def apply_pipeline(
        self,
        value: Decimal | int,
        *,
        stages: Iterable[RoundingStage | str] | None = None,
    ) -> RoundingPipelineResult:
        """Apply rounding stages in either the supplied ``stages`` order or ``self.stage_order``."""
        start_val = _decimal(value, "value")
        order = (
            tuple(RoundingStage(s) for s in stages)
            if stages is not None
            else self.stage_order
        )
        current = start_val
        steps: list[RoundingStepResult] = []
        for stage in order:
            step = self.round_stage(stage, current)
            steps.append(step)
            current = step.output_value
        return RoundingPipelineResult(
            input_value=start_val,
            output_value=current,
            total_residual=current - start_val,
            steps=tuple(steps),
        )


def round_and_average(
    observations: Iterable[Decimal | int],
    *,
    schedule: RoundingSchedule,
    order: AveragingRoundingOrder | str | None = None,
    observation_stage: RoundingStage | str = RoundingStage.INDIVIDUAL_FIXING,
    weights: Iterable[Decimal | int] | None = None,
) -> AveragedRoundingResult:
    """Average observations under an explicit rounding order of operations.

    Demonstrates and enforces contractual order of operations: rounding each
    observation before averaging can yield a different settlement price than
    averaging unrounded observations and rounding only the final average.
    """
    if isinstance(observations, (Mapping, str, bytes)):
        raise TypeError("Supply observations as an ordered sequence")
    if not isinstance(schedule, RoundingSchedule):
        raise TypeError("schedule must be a RoundingSchedule")

    raw_obs = [_decimal(x, "observation") for x in observations]
    if not raw_obs:
        raise ValueError("At least one observation is required")

    obs_stage = RoundingStage(observation_stage)
    eff_order = (
        cast(AveragingRoundingOrder, schedule.averaging_order)
        if order is None
        else AveragingRoundingOrder(order)
    )

    if eff_order in {
        AveragingRoundingOrder.ROUND_OBSERVATIONS_THEN_AVERAGE,
        AveragingRoundingOrder.ROUND_BOTH,
    }:
        used_obs = tuple(schedule.round_stage(obs_stage, x).output_value for x in raw_obs)
    else:
        used_obs = tuple(raw_obs)

    if weights is None:
        exact_avg = sum((Fraction(x) for x in used_obs), Fraction()) / len(used_obs)
    else:
        if isinstance(weights, (Mapping, str, bytes)):
            raise TypeError("Supply weights as an ordered sequence")
        w_list = [_decimal(w, "weight", allow_negative=False) for w in weights]
        if len(w_list) != len(used_obs):
            raise ValueError("Each observation requires exactly one weight")
        total_w = sum((Fraction(w) for w in w_list), Fraction())
        if total_w <= 0:
            raise ValueError("Total weight must be positive")
        exact_avg = (
            sum((Fraction(x) * Fraction(w) for x, w in zip(used_obs, w_list, strict=True)), Fraction())
            / total_w
        )

    unrounded_avg = Decimal(exact_avg.numerator) / Decimal(exact_avg.denominator)

    if eff_order in {
        AveragingRoundingOrder.AVERAGE_THEN_ROUND,
        AveragingRoundingOrder.ROUND_BOTH,
    }:
        final_step = schedule.round_stage(RoundingStage.AVERAGE_SETTLEMENT_PRICE, unrounded_avg)
        final_val = final_step.output_value
    else:
        final_val = unrounded_avg

    return AveragedRoundingResult(
        value=final_val,
        unrounded_average=unrounded_avg,
        observations_used=used_obs,
        order=eff_order,
        residual=final_val - unrounded_avg,
    )
