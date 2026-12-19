"""Core data types, options, adjustment specs, and outcome containers for the evaluation engine (Section 34)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ....core.conventions.enums import RoundingMode
from ...specifications.identifiers import _text
from ..expressions.base import ExpressionNode
from ..linear.base import _normalize_ccy
from ..primitives.types import _exact_decimal
from ..results.base import PayoffResult as StructuredPayoffResult
from ..settlement.types import BaseSettlementOutcome
from ..types import PayoffResult as CorePayoffResult
from .error_policy import EvaluationErrorPolicy, EvaluationErrorRecord

__all__ = (
    "EvaluationBackendKind",
    "EvaluationAdjustmentSpec",
    "EvaluationOptions",
    "InputRequirementSummary",
    "EvaluationOutcome",
    "BatchEvaluationResult",
)


class EvaluationBackendKind(StrEnum):
    """Evaluation dispatch backend targets (Section 34.2 & 34.3)."""

    SCALAR = "scalar"
    TERMINAL = "terminal"
    PERIODIC = "periodic"
    PATH = "path"
    STATEFUL = "stateful"
    CONDITIONAL = "conditional"
    COMPOSITE = "composite"
    EXPRESSION = "expression"
    PARTIAL = "partial"
    SYMBOLIC = "symbolic"
    SCENARIO = "scenario"


@dataclass(frozen=True, slots=True, kw_only=True)
class EvaluationAdjustmentSpec:
    """Post-evaluation contractual adjustments (Section 34.2: FX conversion, rounding, outcome mapping)."""

    target_currency: str | None = None
    fx_rate: Decimal | None = None
    fx_reference: str | None = None
    round_decimals: int | None = None
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN
    map_to_settlement: bool = True
    treat_zero_as_no_obligation: bool = False

    def __post_init__(self) -> None:
        if self.target_currency is not None:
            object.__setattr__(self, "target_currency", _normalize_ccy(self.target_currency, "target_currency"))
        if self.fx_rate is not None:
            fx = _exact_decimal(self.fx_rate, "fx_rate")
            if fx <= Decimal("0"):
                raise ValueError("fx_rate must be > 0")
            object.__setattr__(self, "fx_rate", fx)
        if self.target_currency is not None and self.fx_rate is None:
            raise ValueError("target_currency requires an explicit fx_rate")
        if self.fx_reference is not None:
            object.__setattr__(self, "fx_reference", _text(self.fx_reference, "fx_reference"))
        if self.round_decimals is not None and (
            isinstance(self.round_decimals, bool) or not isinstance(self.round_decimals, int)
        ):
            raise TypeError("round_decimals must be an int or None")
        rm = self.rounding_mode if isinstance(self.rounding_mode, RoundingMode) else RoundingMode(str(self.rounding_mode))
        object.__setattr__(self, "rounding_mode", rm)


@dataclass(frozen=True, slots=True, kw_only=True)
class EvaluationOptions:
    """Configuration options controlling an evaluation engine run."""

    error_policy: EvaluationErrorPolicy = EvaluationErrorPolicy.RAISE
    enable_tracing: bool = True
    enable_caching: bool = False
    validate_context: bool = True
    adjustments: EvaluationAdjustmentSpec | None = None
    backend_override: EvaluationBackendKind | None = None

    def __post_init__(self) -> None:
        ep = (
            self.error_policy
            if isinstance(self.error_policy, EvaluationErrorPolicy)
            else EvaluationErrorPolicy(str(self.error_policy))
        )
        object.__setattr__(self, "error_policy", ep)
        if self.backend_override is not None:
            bo = (
                self.backend_override
                if isinstance(self.backend_override, EvaluationBackendKind)
                else EvaluationBackendKind(str(self.backend_override))
            )
            object.__setattr__(self, "backend_override", bo)


@dataclass(frozen=True, slots=True, kw_only=True)
class InputRequirementSummary:
    """Explicit summary of required, resolved, and missing inputs for a payoff under a context."""

    payoff_id: str
    required_inputs: tuple[str, ...]
    resolved_inputs: tuple[str, ...]
    missing_inputs: tuple[str, ...]

    @property
    def is_complete(self) -> bool:
        return len(self.missing_inputs) == 0


@dataclass(frozen=True, kw_only=True)
class EvaluationOutcome:
    """Complete output of the Section 34 evaluation pipeline."""

    payoff_id: str
    backend: EvaluationBackendKind
    result: StructuredPayoffResult
    core_result: CorePayoffResult | None = None
    settlement_outcome: BaseSettlementOutcome | None = None
    residual_expression: ExpressionNode | None = None
    symbolic_representation: str | None = None
    trace: Any = None  # EvaluationTraceRecord | None
    error: EvaluationErrorRecord | None = None
    from_cache: bool = False


@dataclass(frozen=True, kw_only=True)
class BatchEvaluationResult:
    """Immutable container of multiple evaluation outcomes from ``evaluate_many()``."""

    outcomes: tuple[EvaluationOutcome, ...] = ()
    errors: tuple[EvaluationErrorRecord, ...] = ()

    @property
    def success_count(self) -> int:
        return sum(1 for o in self.outcomes if o.error is None)

    @property
    def failure_count(self) -> int:
        return len(self.errors)
