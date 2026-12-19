"""Contractual quantity optionality (swing / volume flex) with explicit election enforcement (Section 19)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from ..vanilla.base import _extract_exercise_decision
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation
from .tolerance import compute_tolerance_band

__all__ = ("QuantityOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class QuantityOptionPayoff(BaseQuantityPayoff):
    """Contractual volume optionality permitting explicit election inside ``[min_quantity, max_quantity]``.

    Never assumes optimal quantity election: requires an explicit ``ExerciseDecision``
    (``exercise_quantity``) or explicit ``elected_quantity_key``, falling back to ``base_quantity``
    only when ``default_to_base_if_unelected=True`` is contractually stipulated.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.QUANTITY, PayoffCapability.NON_LINEAR}
    )

    base_quantity: Decimal
    min_quantity: Decimal | None = None
    max_quantity: Decimal | None = None
    symmetric_tolerance: Decimal | None = None
    elected_quantity_key: str = "elected_quantity"
    default_to_base_if_unelected: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        q0 = _exact_decimal(self.base_quantity, "base_quantity")
        if q0 < Decimal("0"):
            raise ValueError("base_quantity must be >= 0")
        object.__setattr__(self, "base_quantity", q0)

        if self.symmetric_tolerance is not None:
            band = compute_tolerance_band(q0, self.symmetric_tolerance, unit=self.quantity_unit)
            lo = band.min_quantity if self.min_quantity is None else _exact_decimal(self.min_quantity, "min_quantity")
            hi = band.max_quantity if self.max_quantity is None else _exact_decimal(self.max_quantity, "max_quantity")
        else:
            lo = _exact_decimal(self.min_quantity, "min_quantity") if self.min_quantity is not None else Decimal("0")
            hi = _exact_decimal(self.max_quantity, "max_quantity") if self.max_quantity is not None else q0

        if lo < Decimal("0") or hi < lo:
            raise ValueError(f"Invalid quantity option bounds [{lo}, {hi}]")
        object.__setattr__(self, "min_quantity", lo)
        object.__setattr__(self, "max_quantity", hi)
        object.__setattr__(self, "elected_quantity_key", _text(self.elected_quantity_key, "elected_quantity_key"))
        if not isinstance(self.default_to_base_if_unelected, bool):
            raise TypeError("default_to_base_if_unelected must be a bool")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:election",
                dependency_kind="quantity_election",
                target_reference=self.elected_quantity_key,
            ),
        )

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        elected: Decimal | None = None
        source = "none"

        dec = _extract_exercise_decision(context)
        if dec is not None:
            if not dec.exercised:
                elected = self.base_quantity
                source = f"decision_not_exercised:{dec.decision_id}"
            elif dec.exercise_quantity is not None:
                elected = dec.exercise_quantity
                source = f"decision:{dec.decision_id}"

        if elected is None:
            eq, ok_eq = resolve_linear_input(context, self.elected_quantity_key)
            if ok_eq and eq is not None:
                elected = eq
                source = f"key:{self.elected_quantity_key}"

        if elected is None:
            if self.default_to_base_if_unelected:
                elected = self.base_quantity
                source = "contractual_default_base"
            else:
                return QuantityEvaluation(
                    is_complete=False,
                    unit=self.quantity_unit,
                    basis=QuantityBasis.OPTIONAL,
                    unresolved=(self.elected_quantity_key,),
                    diagnostics=("election_status=pending",),
                )

        assert self.min_quantity is not None and self.max_quantity is not None
        if elected < self.min_quantity or elected > self.max_quantity:
            raise ValueError(
                f"Elected quantity {elected} outside contractual option bounds "
                f"[{self.min_quantity}, {self.max_quantity}]"
            )
        return QuantityEvaluation(
            is_complete=True,
            quantity=elected,
            unit=self.quantity_unit,
            basis=QuantityBasis.OPTIONAL,
            diagnostics=(
                f"election_source={source}",
                f"bounds=[{format(self.min_quantity.normalize(), 'f')}, {format(self.max_quantity.normalize(), 'f')}]",
            ),
        )
