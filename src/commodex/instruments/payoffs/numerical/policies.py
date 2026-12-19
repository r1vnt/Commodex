"""Immutable numerical policies separating exact contractual evaluation from analytical runs (Section 35)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.enums import RoundingMode
from .types import (
    ComparisonContext,
    DivisionByZeroPolicy,
    MixedTypePolicy,
    NonFinitePolicy,
    NumericalBackendKind,
    OverflowPolicy,
    UnderflowPolicy,
)

__all__ = (
    "NumericalPolicy",
    "CONTRACTUAL_DECIMAL_POLICY",
    "ANALYTICAL_FLOAT64_POLICY",
    "VECTOR_ARRAY_POLICY",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class NumericalPolicy:
    """Complete numerical configuration governing precision, domains, rounding, and tolerances."""

    backend: NumericalBackendKind = NumericalBackendKind.DECIMAL
    decimal_precision: int = 28
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN
    division_by_zero: DivisionByZeroPolicy = DivisionByZeroPolicy.RAISE
    non_finite: NonFinitePolicy = NonFinitePolicy.REJECT
    overflow: OverflowPolicy = OverflowPolicy.RAISE
    underflow: UnderflowPolicy = UnderflowPolicy.PRESERVE_SUBNORMAL
    mixed_types: MixedTypePolicy = MixedTypePolicy.STRICT_REJECT
    comparison_context: ComparisonContext = ComparisonContext.CONTRACTUAL_EXACT
    max_magnitude: Decimal | None = None
    underflow_threshold: Decimal | None = None

    def __post_init__(self) -> None:
        b = self.backend if isinstance(self.backend, NumericalBackendKind) else NumericalBackendKind(str(self.backend))
        if isinstance(self.decimal_precision, bool) or not isinstance(self.decimal_precision, int) or self.decimal_precision < 6:
            raise ValueError(f"decimal_precision must be an int >= 6 (got {self.decimal_precision!r})")
        rm = self.rounding_mode if isinstance(self.rounding_mode, RoundingMode) else RoundingMode(str(self.rounding_mode))
        dbz = self.division_by_zero if isinstance(self.division_by_zero, DivisionByZeroPolicy) else DivisionByZeroPolicy(str(self.division_by_zero))
        nf = self.non_finite if isinstance(self.non_finite, NonFinitePolicy) else NonFinitePolicy(str(self.non_finite))
        ov = self.overflow if isinstance(self.overflow, OverflowPolicy) else OverflowPolicy(str(self.overflow))
        uf = self.underflow if isinstance(self.underflow, UnderflowPolicy) else UnderflowPolicy(str(self.underflow))
        mt = self.mixed_types if isinstance(self.mixed_types, MixedTypePolicy) else MixedTypePolicy(str(self.mixed_types))
        cc = self.comparison_context if isinstance(self.comparison_context, ComparisonContext) else ComparisonContext(str(self.comparison_context))

        if cc is ComparisonContext.CONTRACTUAL_EXACT and dbz is DivisionByZeroPolicy.RETURN_NAN:
            raise ValueError("DivisionByZeroPolicy.RETURN_NAN is prohibited under CONTRACTUAL_EXACT")

        object.__setattr__(self, "backend", b)
        object.__setattr__(self, "rounding_mode", rm)
        object.__setattr__(self, "division_by_zero", dbz)
        object.__setattr__(self, "non_finite", nf)
        object.__setattr__(self, "overflow", ov)
        object.__setattr__(self, "underflow", uf)
        object.__setattr__(self, "mixed_types", mt)
        object.__setattr__(self, "comparison_context", cc)


CONTRACTUAL_DECIMAL_POLICY = NumericalPolicy(
    backend=NumericalBackendKind.DECIMAL,
    decimal_precision=28,
    rounding_mode=RoundingMode.HALF_EVEN,
    division_by_zero=DivisionByZeroPolicy.RAISE,
    non_finite=NonFinitePolicy.REJECT,
    overflow=OverflowPolicy.RAISE,
    underflow=UnderflowPolicy.PRESERVE_SUBNORMAL,
    mixed_types=MixedTypePolicy.STRICT_REJECT,
    comparison_context=ComparisonContext.CONTRACTUAL_EXACT,
)

ANALYTICAL_FLOAT64_POLICY = NumericalPolicy(
    backend=NumericalBackendKind.FLOAT64,
    division_by_zero=DivisionByZeroPolicy.RAISE,
    non_finite=NonFinitePolicy.REJECT,
    overflow=OverflowPolicy.RAISE,
    underflow=UnderflowPolicy.FLUSH_TO_ZERO,
    mixed_types=MixedTypePolicy.PROMOTE_TO_FLOAT64,
    comparison_context=ComparisonContext.ANALYTICAL_APPROXIMATION,
)

VECTOR_ARRAY_POLICY = NumericalPolicy(
    backend=NumericalBackendKind.VECTOR_PYTHON,
    division_by_zero=DivisionByZeroPolicy.RAISE,
    non_finite=NonFinitePolicy.REJECT,
    overflow=OverflowPolicy.RAISE,
    underflow=UnderflowPolicy.FLUSH_TO_ZERO,
    mixed_types=MixedTypePolicy.PROMOTE_TO_FLOAT64,
    comparison_context=ComparisonContext.ANALYTICAL_APPROXIMATION,
)
