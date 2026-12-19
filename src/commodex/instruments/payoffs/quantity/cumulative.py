"""Cumulative quantity payoff tracking annual/multi-period min/max obligations via ``PayoffState`` (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..path_dependent.base import extract_numeric_path
from ..primitives.types import _exact_decimal
from ..state_dependent.base import extract_payoff_state
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = (
    "CumulativeQuantityStatus",
    "CumulativeQuantityPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CumulativeQuantityStatus:
    """Cumulative volume standing relative to annual/multi-period minimum and maximum obligations."""

    prior_cumulative: Decimal
    period_quantity: Decimal
    new_cumulative: Decimal
    remaining_to_minimum: Decimal
    remaining_headroom_to_maximum: Decimal | None
    exceeds_maximum: bool
    unit: str


@dataclass(frozen=True, kw_only=True)
class CumulativeQuantityPayoff(BaseQuantityPayoff):
    """Aggregates prior ``PayoffState.cumulative_quantity`` + current period quantity (or path sum) vs min/max limits."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.QUANTITY, PayoffCapability.PATH_DEPENDENT, PayoffCapability.STATE_DEPENDENT}
    )

    period_quantity: BaseQuantityPayoff | None = None
    quantity_path_key: str | None = None
    expected_periods: int | None = None
    min_cumulative: Decimal = Decimal("0")
    max_cumulative: Decimal | None = None
    enforce_max_cap: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.period_quantity is None and self.quantity_path_key is None:
            raise ValueError("CumulativeQuantityPayoff requires period_quantity or quantity_path_key")
        if self.period_quantity is not None:
            if not isinstance(self.period_quantity, BaseQuantityPayoff):
                raise TypeError("period_quantity must be a BaseQuantityPayoff")
            if self.period_quantity.quantity_unit != self.quantity_unit:
                raise ValueError("period_quantity unit must match quantity_unit")
        if self.quantity_path_key is not None:
            object.__setattr__(self, "quantity_path_key", _text(self.quantity_path_key, "quantity_path_key"))
        mc = _exact_decimal(self.min_cumulative, "min_cumulative")
        if mc < Decimal("0"):
            raise ValueError("min_cumulative must be >= 0")
        object.__setattr__(self, "min_cumulative", mc)
        mx = _exact_decimal(self.max_cumulative, "max_cumulative") if self.max_cumulative is not None else None
        if mx is not None and mx < mc:
            raise ValueError(f"max_cumulative ({mx}) cannot be less than min_cumulative ({mc})")
        object.__setattr__(self, "max_cumulative", mx)

    def evaluate_cumulative_status(self, context: Any) -> CumulativeQuantityStatus | None:
        state = extract_payoff_state(context)
        prior = state.cumulative_quantity if (state is not None and state.cumulative_quantity is not None) else Decimal("0")

        if self.quantity_path_key is not None:
            pe = extract_numeric_path(context, self.quantity_path_key, expected_length=self.expected_periods)
            if not pe.is_complete:
                return None
            period_q = sum(pe.values, Decimal("0"))
        else:
            assert self.period_quantity is not None
            qe = self.period_quantity.resolve_quantity(context)
            if not qe.is_complete or qe.quantity is None:
                return None
            period_q = qe.quantity

        new_cum = prior + period_q
        rem_min = max(self.min_cumulative - new_cum, Decimal("0"))
        if self.max_cumulative is not None:
            rem_max: Decimal | None = max(self.max_cumulative - new_cum, Decimal("0"))
            exceeds = new_cum > self.max_cumulative
        else:
            rem_max = None
            exceeds = False

        return CumulativeQuantityStatus(
            prior_cumulative=prior,
            period_quantity=period_q,
            new_cumulative=new_cum,
            remaining_to_minimum=rem_min,
            remaining_headroom_to_maximum=rem_max,
            exceeds_maximum=exceeds,
            unit=self.quantity_unit,
        )

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        st = self.evaluate_cumulative_status(context)
        if st is None:
            is_partial = False
            unres: tuple[str, ...] = ()
            if self.quantity_path_key is not None:
                pe = extract_numeric_path(context, self.quantity_path_key, expected_length=self.expected_periods)
                is_partial = pe.is_partial
                unres = (self.quantity_path_key,)
            elif self.period_quantity is not None:
                qe = self.period_quantity.resolve_quantity(context)
                is_partial = qe.is_partial
                unres = qe.unresolved
            return QuantityEvaluation(
                is_complete=False,
                is_partial=is_partial,
                unit=self.quantity_unit,
                basis=QuantityBasis.CUMULATIVE,
                unresolved=unres,
            )

        out_q = (
            min(st.new_cumulative, self.max_cumulative)
            if (self.enforce_max_cap and self.max_cumulative is not None)
            else st.new_cumulative
        )
        return QuantityEvaluation(
            is_complete=True,
            quantity=out_q,
            unit=self.quantity_unit,
            basis=QuantityBasis.CUMULATIVE,
            diagnostics=(
                f"prior_cumulative={format(st.prior_cumulative.normalize(), 'f')}",
                f"period_quantity={format(st.period_quantity.normalize(), 'f')}",
                f"remaining_to_minimum={format(st.remaining_to_minimum.normalize(), 'f')}",
                f"exceeds_maximum={st.exceeds_maximum}",
            ),
        )
