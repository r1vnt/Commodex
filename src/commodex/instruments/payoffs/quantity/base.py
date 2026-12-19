"""Shared immutable base for contractual commodity quantity payoffs and optionality (Section 19)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import BasePayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import RoundingConfig, _extract_mode, apply_rounding
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..types import PayoffResult

__all__ = (
    "QuantityBasis",
    "QuantityEvaluation",
    "BaseQuantityPayoff",
)


class QuantityBasis(StrEnum):
    """Contractual determination basis for a commodity quantity payoff (Section 19.1)."""

    FIXED = "fixed"
    RATE_BASED = "rate_based"
    PROFILED = "profiled"
    VARIABLE = "variable"
    NOMINATED = "nominated"
    METERED = "metered"
    PRODUCTION_LINKED = "production_linked"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    TOLERANCE = "tolerance"
    TIERED = "tiered"
    CUMULATIVE = "cumulative"
    DEFICIENCY = "deficiency"
    EXCESS = "excess"
    OPTIONAL = "optional"
    CONDITIONAL = "conditional"


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityEvaluation:
    """Resolved physical quantity with explicit unit, completeness status, and component breakdown."""

    is_complete: bool
    is_partial: bool = False
    quantity: Decimal | None = None
    unit: str = "1"
    basis: QuantityBasis = QuantityBasis.FIXED
    unresolved: tuple[str, ...] = ()
    breakdown: tuple[tuple[str, Decimal], ...] = ()
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class BaseQuantityPayoff(BasePayoff):
    """Common immutable base emitting ``PayoffOutcomeType.QUANTITY`` results with explicit physical units."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset({PayoffCapability.QUANTITY})

    quantity_unit: str
    commodity_reference: str | None = None
    allow_negative: bool = False
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        u = _text(self.quantity_unit, "quantity_unit")
        validate_unit_string(u)
        object.__setattr__(self, "quantity_unit", u)
        if self.commodity_reference is not None:
            object.__setattr__(self, "commodity_reference", _text(self.commodity_reference, "commodity_reference"))
        if not isinstance(self.allow_negative, bool):
            raise TypeError("allow_negative must be a bool")

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        """Subclasses resolve the contractual quantity into a :class:`QuantityEvaluation`."""
        raise NotImplementedError

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        qe = self.resolve_quantity(context)
        if not qe.is_complete or qe.quantity is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if qe.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=eval_mode,
                value=None,
                quantity=None,
                unit=self.quantity_unit,
                unresolved_requirements=qe.unresolved,
                diagnostics=(f"quantity_basis={qe.basis.value}", *qe.diagnostics),
            )

        qty = _exact_decimal(qe.quantity, "resolved_quantity")
        if not self.allow_negative and qty < Decimal("0"):
            raise ValueError(f"Negative quantity ({qty}) disallowed for {self.payoff_id!r}")
        qty = apply_rounding(qty, self.rounding, unit=self.quantity_unit)

        comps = tuple(
            PayoffResult(
                payoff_id=f"{self.payoff_id}:{label}",
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=eval_mode,
                value=None,
                quantity=val,
                unit=self.quantity_unit,
            )
            for label, val in qe.breakdown
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.QUANTITY,
            mode=eval_mode,
            value=None,  # Pure quantity outcome — monetary conversion uses a separate pricing/payment methodology
            quantity=qty,
            unit=self.quantity_unit,
            component_results=comps,
            diagnostics=(
                f"quantity_basis={qe.basis.value}",
                f"quantity={format(qty.normalize(), 'f')}",
                f"unit={self.quantity_unit}",
                *qe.diagnostics,
            ),
        )
