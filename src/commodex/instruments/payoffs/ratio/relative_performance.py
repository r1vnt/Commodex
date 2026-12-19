"""Relative performance ratio payoff ``R = (a * S_1 / S_{1,0}) / (b * S_2 / S_{2,0})`` (Section 15)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseRatioPayoff, RatioLevelEvaluation
from .denominator_policy import evaluate_ratio_quotient

__all__ = ("RelativePerformancePayoff",)


@dataclass(frozen=True, kw_only=True)
class RelativePerformancePayoff(BaseRatioPayoff):
    """Dimensionless ratio of normalised performances ``(a * S_1/S_{1,0}) / (b * S_2/S_{2,0})``."""

    numerator_initial_price: Decimal | None = None
    numerator_initial_price_key: str | None = None
    denominator_initial_price: Decimal | None = None
    denominator_initial_price_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.numerator_initial_price is not None:
            nip = _exact_decimal(self.numerator_initial_price, "numerator_initial_price")
            if nip <= Decimal("0"):
                raise ValueError(f"numerator_initial_price must be > 0 (got {nip})")
            object.__setattr__(self, "numerator_initial_price", nip)
        if self.numerator_initial_price_key is not None:
            object.__setattr__(
                self, "numerator_initial_price_key", _text(self.numerator_initial_price_key, "numerator_initial_price_key")
            )
        if self.numerator_initial_price is None and self.numerator_initial_price_key is None:
            raise ValueError(
                "RelativePerformancePayoff requires numerator_initial_price or numerator_initial_price_key"
            )

        if self.denominator_initial_price is not None:
            dip = _exact_decimal(self.denominator_initial_price, "denominator_initial_price")
            if dip <= Decimal("0"):
                raise ValueError(f"denominator_initial_price must be > 0 (got {dip})")
            object.__setattr__(self, "denominator_initial_price", dip)
        if self.denominator_initial_price_key is not None:
            object.__setattr__(
                self,
                "denominator_initial_price_key",
                _text(self.denominator_initial_price_key, "denominator_initial_price_key"),
            )
        if self.denominator_initial_price is None and self.denominator_initial_price_key is None:
            raise ValueError(
                "RelativePerformancePayoff requires denominator_initial_price or denominator_initial_price_key"
            )

    @property
    def ratio_unit(self) -> str:
        return "1"

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = list(super().get_dependencies())
        if self.numerator_initial_price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:numerator:initial",
                    dependency_kind="observable",
                    target_reference=self.numerator_initial_price_key,
                )
            )
        if self.denominator_initial_price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:denominator:initial",
                    dependency_kind="observable",
                    target_reference=self.denominator_initial_price_key,
                )
            )
        return tuple(deps)

    def compute_ratio(self, context: Any) -> RatioLevelEvaluation:
        s1, miss1 = self._resolve_leg(self.numerator, context)
        s2, miss2 = self._resolve_leg(self.denominator, context)
        s1_0, ok1 = resolve_linear_input(
            context, self.numerator_initial_price_key, static_value=self.numerator_initial_price, is_parameter=True
        )
        s2_0, ok2 = resolve_linear_input(
            context, self.denominator_initial_price_key, static_value=self.denominator_initial_price, is_parameter=True
        )

        missing: list[str] = [*miss1, *miss2]
        if not ok1 or s1_0 is None:
            missing.append(self.numerator_initial_price_key or "numerator_initial_price")
        if not ok2 or s2_0 is None:
            missing.append(self.denominator_initial_price_key or "denominator_initial_price")

        if missing or s1 is None or s2 is None or s1_0 is None or s2_0 is None:
            has_any = any(v is not None for v in (s1, s2))
            return RatioLevelEvaluation(
                status=EvaluationStatus.PARTIAL if has_any else EvaluationStatus.UNRESOLVED,
                ratio_value=None,
                scaled_numerator=None,
                scaled_denominator=None,
                numerator_unit="1",
                denominator_unit="1",
                ratio_unit="1",
                unresolved=tuple(dict.fromkeys(missing)),
            )

        if s1_0 <= Decimal("0") or s2_0 <= Decimal("0"):
            raise ValueError("Initial reference prices for RelativePerformancePayoff must be > 0")

        perf_1 = s1 / s1_0
        perf_2 = s2 / s2_0
        de = evaluate_ratio_quotient(
            perf_1,
            perf_2,
            numerator_coeff=self.numerator.coefficient,
            denominator_coeff=self.denominator.coefficient,
            policy=self.denominator_policy,
        )
        if not de.is_valid:
            return RatioLevelEvaluation(
                status=EvaluationStatus.UNRESOLVED if de.is_unresolved else EvaluationStatus.INVALID,
                ratio_value=None,
                scaled_numerator=de.scaled_numerator,
                scaled_denominator=de.scaled_denominator,
                numerator_unit="1",
                denominator_unit="1",
                ratio_unit="1",
                near_zero_warning=de.near_zero_warning,
                unresolved=(self.denominator.observable_key,) if de.is_unresolved else (),
                diagnostics=de.diagnostics,
            )

        return RatioLevelEvaluation(
            status=EvaluationStatus.COMPLETE,
            ratio_value=de.ratio_value,
            scaled_numerator=de.scaled_numerator,
            scaled_denominator=de.scaled_denominator,
            numerator_unit="1",
            denominator_unit="1",
            ratio_unit="1",
            near_zero_warning=de.near_zero_warning,
            diagnostics=de.diagnostics,
        )
