"""Directional threshold crossing detection and crossing-triggered payoffs (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import extract_numeric_path

__all__ = (
    "CrossingDirection",
    "ThresholdCrossingEvent",
    "CrossingSummary",
    "detect_threshold_crossings",
    "CrossingPayoff",
)


class CrossingDirection(StrEnum):
    UPWARD = "upward"
    DOWNWARD = "downward"
    EITHER = "either"


@dataclass(frozen=True, slots=True, kw_only=True)
class ThresholdCrossingEvent:
    """Single detected threshold breach/crossing event along an observation path."""

    step_index: int
    value: Decimal
    previous_value: Decimal | None
    direction: CrossingDirection


@dataclass(frozen=True, slots=True, kw_only=True)
class CrossingSummary:
    """All threshold crossings detected along an observation path."""

    level: Decimal
    events: tuple[ThresholdCrossingEvent, ...]

    @property
    def crossed(self) -> bool:
        return len(self.events) > 0

    @property
    def crossing_count(self) -> int:
        return len(self.events)

    @property
    def first_crossing_index(self) -> int | None:
        return self.events[0].step_index if self.events else None


def detect_threshold_crossings(
    values: Sequence[Decimal],
    *,
    level: Decimal,
    direction: CrossingDirection = CrossingDirection.UPWARD,
    inclusive: bool = True,
    strict_transition: bool = False,
) -> CrossingSummary:
    """Detect threshold breaches or strict side-to-side transitions across ``level``."""
    lvl = _exact_decimal(level, "level")
    d = direction if isinstance(direction, CrossingDirection) else CrossingDirection(str(direction))
    vs = [_exact_decimal(v, "path_value") for v in values]
    events: list[ThresholdCrossingEvent] = []

    def _is_above(x: Decimal) -> bool:
        return x >= lvl if inclusive else x > lvl

    def _is_below(x: Decimal) -> bool:
        return x <= lvl if inclusive else x < lvl

    for idx, v in enumerate(vs):
        prev = vs[idx - 1] if idx > 0 else None
        if strict_transition:
            if prev is None:
                continue
            if d in (CrossingDirection.UPWARD, CrossingDirection.EITHER) and not _is_above(prev) and _is_above(v):
                events.append(ThresholdCrossingEvent(step_index=idx, value=v, previous_value=prev, direction=CrossingDirection.UPWARD))
            if d in (CrossingDirection.DOWNWARD, CrossingDirection.EITHER) and not _is_below(prev) and _is_below(v):
                events.append(ThresholdCrossingEvent(step_index=idx, value=v, previous_value=prev, direction=CrossingDirection.DOWNWARD))
        else:
            if d is CrossingDirection.UPWARD and _is_above(v):
                events.append(ThresholdCrossingEvent(step_index=idx, value=v, previous_value=prev, direction=CrossingDirection.UPWARD))
            elif d is CrossingDirection.DOWNWARD and _is_below(v):
                events.append(ThresholdCrossingEvent(step_index=idx, value=v, previous_value=prev, direction=CrossingDirection.DOWNWARD))
            elif d is CrossingDirection.EITHER and (_is_above(v) or _is_below(v)):
                ev_dir = CrossingDirection.UPWARD if v >= lvl else CrossingDirection.DOWNWARD
                events.append(ThresholdCrossingEvent(step_index=idx, value=v, previous_value=prev, direction=ev_dir))

    return CrossingSummary(level=lvl, events=tuple(events))


@dataclass(frozen=True, kw_only=True)
class CrossingPayoff(NonLinearPayoff):
    """Pays ``payout_if_crossed`` (or ``payout_per_crossing * count``) when a path crosses ``level``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.NON_LINEAR, PayoffCapability.PATH_DEPENDENT, PayoffCapability.CONDITIONAL}
    )

    path_key: str
    level: Decimal
    currency: str
    direction: CrossingDirection = CrossingDirection.UPWARD
    inclusive: bool = True
    strict_transition: bool = False
    payout_if_crossed: Decimal = Decimal("0")
    payout_per_crossing: Decimal | None = None
    expected_length: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "level", _exact_decimal(self.level, "level"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        d = self.direction if isinstance(self.direction, CrossingDirection) else CrossingDirection(str(self.direction))
        object.__setattr__(self, "direction", d)
        object.__setattr__(self, "payout_if_crossed", _exact_decimal(self.payout_if_crossed, "payout_if_crossed"))
        if self.payout_per_crossing is not None:
            object.__setattr__(self, "payout_per_crossing", _exact_decimal(self.payout_per_crossing, "payout_per_crossing"))

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.path_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:path:{self.path_key}",
                dependency_kind="observation_path",
                target_reference=self.path_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        ext = extract_numeric_path(context, self.path_key, expected_length=self.expected_length)
        if not ext.is_complete:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if ext.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.path_key,),
            )

        summary = detect_threshold_crossings(
            ext.values,
            level=self.level,
            direction=self.direction,
            inclusive=self.inclusive,
            strict_transition=self.strict_transition,
        )
        if self.payout_per_crossing is not None:
            val = self.payout_per_crossing * Decimal(summary.crossing_count)
        else:
            val = self.payout_if_crossed if summary.crossed else Decimal("0")
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"crossed={summary.crossed}", f"crossing_count={summary.crossing_count}"),
        )
