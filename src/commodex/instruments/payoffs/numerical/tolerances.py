"""Strict separation between numerical approximation tolerances and exact contractual thresholds (Section 35.3).

Critical Section 35.3 rule:
A floating-point epsilon MUST NEVER silently alter contractual exercise, barrier, or strike
eligibility. A digital contract triggered at precisely USD 75 MUST NOT trigger at USD 74.9999
merely because a numerical approximation tolerance considers the two values close.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..conditional.comparison import ComparisonOperator, evaluate_comparison_operator
from ..primitives.types import _exact_decimal
from .non_finite import validate_finite
from .types import ComparisonContext

__all__ = (
    "NumericalTolerance",
    "is_numerically_close",
    "compare_contractual_exact",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class NumericalTolerance:
    """Explicit numerical tolerance used ONLY for analytical verification (NEVER for contractual triggers)."""

    abs_tol: Decimal = Decimal("1e-9")
    rel_tol: Decimal = Decimal("1e-9")

    def __post_init__(self) -> None:
        a = _exact_decimal(self.abs_tol, "abs_tol")
        r = _exact_decimal(self.rel_tol, "rel_tol")
        if a < Decimal("0") or r < Decimal("0"):
            raise ValueError("abs_tol and rel_tol must be >= 0")
        object.__setattr__(self, "abs_tol", a)
        object.__setattr__(self, "rel_tol", r)


def is_numerically_close(
    a: Decimal | float | int,
    b: Decimal | float | int,
    *,
    tolerance: NumericalTolerance = NumericalTolerance(),
    context: ComparisonContext = ComparisonContext.ANALYTICAL_APPROXIMATION,
) -> bool:
    """Verify whether two numerical approximations agree within ``tolerance``.

    Raises ``ValueError`` if invoked under ``ComparisonContext.CONTRACTUAL_EXACT`` so
    numerical epsilons can never accidentally leak into contractual eligibility logic.
    """
    if context is ComparisonContext.CONTRACTUAL_EXACT:
        raise ValueError(
            "Numerical tolerance comparison is prohibited under ComparisonContext.CONTRACTUAL_EXACT; "
            "use compare_contractual_exact() for strike, barrier, and exercise eligibility."
        )
    validate_finite(a, name="a")
    validate_finite(b, name="b")
    af = float(a)
    bf = float(b)
    diff = abs(af - bf)
    bound = max(float(tolerance.abs_tol), float(tolerance.rel_tol) * max(abs(af), abs(bf)))
    return diff <= bound


def compare_contractual_exact(
    left: Decimal | int | str,
    operator: ComparisonOperator,
    right: Decimal | int | str,
) -> bool:
    """Exact zero-epsilon comparison for contractual strikes, barriers, and digital triggers (Section 35.3)."""
    ld = _exact_decimal(left, "left")
    rd = _exact_decimal(right, "right")
    op = operator if isinstance(operator, ComparisonOperator) else ComparisonOperator(str(operator))
    return evaluate_comparison_operator(ld, op, rd, tolerance=Decimal("0"))
