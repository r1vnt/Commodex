"""Shared immutable base and Core day-count / rate resolution helpers for financing payoffs (Section 26).

Consumes Core day-count, payment, collateral, and settlement conventions without implementing
default probabilities, CVA, FVA, or collateral optimisation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, ClassVar

from ....core.conventions.day_count import DayCountConvention
from ...observables.rates.compounding import rate_year_fraction, resolve_rate_day_count
from ...observables.rates.types import RateObservation
from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import (
    RoundingConfig,
    _normalize_ccy,
    resolve_linear_input,
    validate_contract_multiplier,
)
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide

__all__ = (
    "resolve_accrual_fraction",
    "resolve_rate_decimal",
    "resolve_financing_object",
    "BaseFinancingPayoff",
)

_ZERO = Decimal("0")


def _req_date(val: date, name: str) -> date:
    if type(val) is not date:
        raise TypeError(f"{name} must be an exact datetime.date (got {type(val).__name__})")
    return val


def resolve_accrual_fraction(
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    day_count_convention: DayCountConvention | str = "ACT/360",
    explicit_accrual_fraction: Decimal | None = None,
) -> Decimal:
    """Compute exact day-count fraction alpha via Core Conventions (or return explicit fraction)."""
    if explicit_accrual_fraction is not None:
        alpha = _exact_decimal(explicit_accrual_fraction, "accrual_fraction")
        if alpha < _ZERO:
            raise ValueError(f"accrual_fraction must be >= 0 (got {alpha})")
        return alpha
    if start_date is None or end_date is None:
        raise ValueError("Provide either explicit_accrual_fraction or both start_date and end_date")
    s = _req_date(start_date, "start_date")
    e = _req_date(end_date, "end_date")
    if e < s:
        raise ValueError(f"end_date ({e}) cannot precede start_date ({s})")
    return rate_year_fraction(s, e, day_count_convention)


def resolve_financing_object(context: Any, key: str) -> tuple[Any, bool]:
    """Retrieve a structured rate/collateral/financing object from PayoffContext or Mapping."""
    if context is None:
        return None, False
    if isinstance(context, Mapping):
        if key in context and context[key] is not None:
            return context[key], True
        return None, False
    if hasattr(context, "get_observation_value"):
        val, ok, _ = context.get_observation_value(key)
        if ok and val is not None:
            return val, True
    params = getattr(context, "contractual_parameters", None)
    if params is not None:
        val = params.get(key)
        if val is not None:
            return val, True
    return None, False


def resolve_rate_decimal(
    context: Any,
    key: str | None,
    *,
    static_value: Decimal | None = None,
) -> tuple[Decimal | None, bool]:
    """Resolve an annualised decimal rate from a RateObservation or exact Decimal (never coercing missing fixings)."""
    if key is not None:
        raw, ok = resolve_financing_object(context, key)
        if ok and isinstance(raw, RateObservation):
            return raw.as_decimal_rate, True
        return resolve_linear_input(context, key, static_value=None, is_parameter=True)
    if static_value is not None:
        return _exact_decimal(static_value, "rate"), True
    return None, False


@dataclass(frozen=True, kw_only=True)
class BaseFinancingPayoff(NonLinearPayoff):
    """Common immutable base for commodity financing, interest, repo, lease, royalty, and streaming payoffs."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset({PayoffCapability.SCALAR})

    currency: str
    day_count_convention: str = "ACT/360"
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER  # HOLDER = lender/receiver (+1), WRITER = borrower/payer (-1)
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        dcc = _text(self.day_count_convention, "day_count_convention")
        resolve_rate_day_count(dcc)  # Validate against Core DayCountRegistry
        object.__setattr__(self, "day_count_convention", dcc)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
