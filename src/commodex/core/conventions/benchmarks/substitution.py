"""Benchmark substitution rules and spread-adjustment conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .enums import SubstitutionAdjustmentType, SubstitutionBasis
from .identifiers import BenchmarkId

__all__ = [
    "BenchmarkSubstitutionRule",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


@dataclass(frozen=True, slots=True)
class BenchmarkSubstitutionRule:
    """Contractual rule mapping a discontinued or disrupted benchmark to its replacement."""

    original_benchmark_id: BenchmarkId | str
    replacement_benchmark_id: BenchmarkId | str
    basis: SubstitutionBasis = SubstitutionBasis.PRE_AGREED_SUCCESSOR
    adjustment_type: SubstitutionAdjustmentType = SubstitutionAdjustmentType.NONE
    spread_adjustment: Decimal = Decimal("0")
    effective_date: date | None = None
    unit_conversion_required: bool = False
    currency_conversion_required: bool = False
    requires_counterparty_consent: bool = False
    notes: str = ""

    def __post_init__(self) -> None:
        orig = BenchmarkId.coerce(self.original_benchmark_id)
        repl = BenchmarkId.coerce(self.replacement_benchmark_id)
        if orig == repl:
            raise ValueError("replacement_benchmark_id must differ from original_benchmark_id")
        spread = _decimal(self.spread_adjustment, "spread_adjustment")
        if self.effective_date is not None:
            _exact_date(self.effective_date, "effective_date")
        for flag_name in (
            "unit_conversion_required",
            "currency_conversion_required",
            "requires_counterparty_consent",
        ):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "original_benchmark_id", orig)
        object.__setattr__(self, "replacement_benchmark_id", repl)
        object.__setattr__(self, "basis", SubstitutionBasis(self.basis))
        object.__setattr__(
            self, "adjustment_type", SubstitutionAdjustmentType(self.adjustment_type)
        )
        object.__setattr__(self, "spread_adjustment", spread)

    def adjusted_replacement_price(self, replacement_price: Decimal | int | str) -> Decimal:
        """Apply additive spread adjustment (if configured) to a replacement benchmark price."""
        price = _decimal(replacement_price, "replacement_price")
        if self.adjustment_type is SubstitutionAdjustmentType.NONE:
            return price
        if self.adjustment_type in (
            SubstitutionAdjustmentType.FIXED_SPREAD,
            SubstitutionAdjustmentType.HISTORICAL_MEDIAN_SPREAD,
            SubstitutionAdjustmentType.HISTORICAL_MEAN_SPREAD,
        ):
            return price + self.spread_adjustment
        raise ValueError(
            f"Substitution adjustment {self.adjustment_type.value!r} requires an external formula"
        )
