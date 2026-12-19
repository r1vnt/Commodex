"""Multi-window lookback payoff aggregating independent lookback monitoring periods (Section 12)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..base import PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_rounding
from ..types import PayoffDependency, PayoffResult
from .base import BaseLookbackPayoff

__all__ = ("MultiWindowLookbackPayoff",)


@dataclass(frozen=True, kw_only=True)
class MultiWindowLookbackPayoff(BaseLookbackPayoff):
    """Evaluates multiple distinct lookback window payoffs independently and preserves every window in ``component_results``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.PERIODIC,
            PayoffCapability.COMPOSITE,
        }
    )

    windows: tuple[BaseLookbackPayoff, ...]
    right: PayoffRight = PayoffRight.CALL
    path_key: str = "derived"

    def __post_init__(self) -> None:
        ws = tuple(self.windows)
        if not ws:
            raise ValueError("MultiWindowLookbackPayoff requires at least one lookback window payoff")
        seen: set[str] = set()
        for w in ws:
            if not isinstance(w, BaseLookbackPayoff):
                raise TypeError("All windows must be BaseLookbackPayoff instances")
            if w.payoff_id in seen:
                raise ValueError(f"Duplicate window payoff_id {w.payoff_id!r}")
            seen.add(w.payoff_id)
        object.__setattr__(self, "windows", ws)
        object.__setattr__(self, "right", ws[0].right)
        object.__setattr__(self, "path_key", ws[0].path_key)
        super().__post_init__()

    def get_components(self) -> tuple[BaseLookbackPayoff, ...]:
        return self.windows

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for w in self.windows:
            deps.extend(w.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        results: list[PayoffResult] = []
        unresolved: list[str] = []
        total = Decimal("0")
        completed = 0

        for w in self.windows:
            res = w.evaluate(context)
            results.append(res)
            if res.status is EvaluationStatus.COMPLETE and res.value is not None:
                completed += 1
                total += res.value
            else:
                unresolved.extend(res.unresolved_requirements)

        if completed == len(self.windows):
            status = EvaluationStatus.COMPLETE
            agg: Decimal | None = apply_rounding(total, self.rounding, unit=self.currency)
        elif completed > 0:
            status = EvaluationStatus.PARTIAL
            agg = None
        else:
            status = EvaluationStatus.UNRESOLVED
            agg = None

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=status,
            outcome_type=PayoffOutcomeType.CASH,
            mode=mode,
            value=agg,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(results),
            unresolved_requirements=tuple(dict.fromkeys(unresolved)),
            diagnostics=(f"completed_windows={completed}/{len(self.windows)}",),
        )
