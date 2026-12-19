"""Single settlement-period wrapper linear payoff with explicit period dates (Section 7.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..types import PayoffDependency, PayoffResult
from .base import BaseLinearPayoff

__all__ = ("PeriodicLinearPayoff",)


@dataclass(frozen=True, kw_only=True)
class PeriodicLinearPayoff(BaseLinearPayoff):
    """Single settlement-period linear payoff binding an underlying linear leg to a contractual period window."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.PERIODIC}
    )

    period_id: str
    underlying_payoff: BaseLinearPayoff
    start_date: date | None = None
    end_date: date | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        if not isinstance(self.underlying_payoff, BaseLinearPayoff):
            raise TypeError("underlying_payoff must be a BaseLinearPayoff")
        if self.start_date is not None and self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("PeriodicLinearPayoff.end_date cannot precede start_date")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self.underlying_payoff.get_dependencies()

    def evaluate(self, context: Any) -> PayoffResult:
        inner = self.underlying_payoff.evaluate(context)
        diag = list(inner.diagnostics)
        diag.append(f"period_id={self.period_id}")
        if self.start_date is not None:
            diag.append(f"start_date={self.start_date.isoformat()}")
        if self.end_date is not None:
            diag.append(f"end_date={self.end_date.isoformat()}")
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=inner.status,
            outcome_type=inner.outcome_type,
            mode=inner.mode,
            value=inner.value,
            quantity=inner.quantity,
            currency=inner.currency,
            unit=inner.unit,
            component_results=inner.component_results,
            unresolved_requirements=inner.unresolved_requirements,
            diagnostics=tuple(diag),
        )
