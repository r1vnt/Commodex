"""Periodic and event-driven path resetting infrastructure (cliquets, ratchets, resets) (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import extract_numeric_path

__all__ = (
    "ResetSegmentResult",
    "PathResetResult",
    "apply_path_resets",
    "ResettingPathPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ResetSegmentResult:
    """Single reset period outcome between consecutive reset indices."""

    segment_index: int
    start_value: Decimal
    end_value: Decimal
    raw_change: Decimal
    capped_floored_change: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class PathResetResult:
    """Aggregate result across all reset segments of a path."""

    segments: tuple[ResetSegmentResult, ...]
    total_accumulated: Decimal


def apply_path_resets(
    values: Sequence[Decimal],
    *,
    reset_indices: Sequence[int] | None = None,
    use_relative_return: bool = False,
    local_floor: Decimal | None = None,
    local_cap: Decimal | None = None,
) -> PathResetResult:
    """Partition ``values`` at reset boundaries and compute per-period changes with local caps/floors."""
    vs = [_exact_decimal(v, "path_value") for v in values]
    if len(vs) < 2:
        raise ValueError("apply_path_resets requires at least 2 observations")
    lf = _exact_decimal(local_floor, "local_floor") if local_floor is not None else None
    lc = _exact_decimal(local_cap, "local_cap") if local_cap is not None else None
    if lf is not None and lc is not None and lf > lc:
        raise ValueError(f"local_floor ({lf}) cannot exceed local_cap ({lc})")

    if reset_indices is None:
        boundaries = list(range(len(vs)))
    else:
        boundaries = sorted(set(reset_indices))
        if boundaries[0] != 0:
            boundaries = [0] + boundaries
        if boundaries[-1] != len(vs) - 1:
            boundaries.append(len(vs) - 1)
        if boundaries[0] < 0 or boundaries[-1] >= len(vs):
            raise ValueError("reset_indices out of bounds for path length")

    segments: list[ResetSegmentResult] = []
    total = Decimal("0")
    for seg_idx in range(len(boundaries) - 1):
        s_val = vs[boundaries[seg_idx]]
        e_val = vs[boundaries[seg_idx + 1]]
        if use_relative_return:
            if s_val == Decimal("0"):
                raise ValueError(f"Zero base value at reset index {boundaries[seg_idx]} prohibits relative return")
            raw = (e_val - s_val) / s_val
        else:
            raw = e_val - s_val
        adj = raw
        if lf is not None:
            adj = max(adj, lf)
        if lc is not None:
            adj = min(adj, lc)
        total += adj
        segments.append(
            ResetSegmentResult(
                segment_index=seg_idx,
                start_value=s_val,
                end_value=e_val,
                raw_change=raw,
                capped_floored_change=adj,
            )
        )
    return PathResetResult(segments=tuple(segments), total_accumulated=total)


@dataclass(frozen=True, kw_only=True)
class ResettingPathPayoff(NonLinearPayoff):
    """Accumulates locally floored/capped changes across reset dates with optional global floor/cap."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.NON_LINEAR, PayoffCapability.PATH_DEPENDENT, PayoffCapability.SCALAR}
    )

    path_key: str
    currency: str
    notional: Decimal = Decimal("1")
    reset_indices: tuple[int, ...] | None = None
    use_relative_return: bool = False
    local_floor: Decimal | None = None
    local_cap: Decimal | None = None
    global_floor: Decimal | None = None
    global_cap: Decimal | None = None
    expected_length: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        object.__setattr__(self, "notional", _exact_decimal(self.notional, "notional"))
        if self.reset_indices is not None:
            object.__setattr__(self, "reset_indices", tuple(int(i) for i in self.reset_indices))
        for attr in ("local_floor", "local_cap", "global_floor", "global_cap"):
            v = getattr(self, attr)
            if v is not None:
                object.__setattr__(self, attr, _exact_decimal(v, attr))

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
        if not ext.is_complete or len(ext.values) < 2:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if ext.values else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.path_key,),
            )

        res = apply_path_resets(
            ext.values,
            reset_indices=self.reset_indices,
            use_relative_return=self.use_relative_return,
            local_floor=self.local_floor,
            local_cap=self.local_cap,
        )
        acc = res.total_accumulated
        if self.global_floor is not None:
            acc = max(acc, self.global_floor)
        if self.global_cap is not None:
            acc = min(acc, self.global_cap)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=self.notional * acc,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"segments={len(res.segments)}", f"accumulated={acc}"),
        )
