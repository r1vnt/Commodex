"""Shared building blocks for sector swaps (section 15).

A sector class wraps one generic :class:`SwapInstrument` and adds only the
rules of its sector, as the futures sector contracts wrap a generic
contract. Calendars, benchmarks, peak hours, gas-day starts, densities, heat
contents, yields and content bases are configuration supplied by the user:
none is built in.

The wrapped swap is never copied or altered, so everything generic
(schedules, legs, netting, settlement, lifecycle) keeps working on ``swap``.
The sector-neutral physical terms (stated factors, quality limits, unit
eligibility) live in :mod:`commodex.instruments.base.support.physical`,
shared with every family; they are re-exported here with conversion errors
raised as swap errors.

Products owned elsewhere (section 15.7) are not built here. Temperature
and rainfall swaps belong in ``weather/``; variance, volatility and
correlation swaps in ``structured/``; swaptions, caps, floors and collars
in ``options/``; metal leasing and repo in ``financing/``; index
construction in ``indices/``. Those packages reuse the swap schedules,
legs and netting.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from ...base.support import physical as _physical
from ...base.support.physical import (
    ConvertedQuantity,
    Measurement,
    PhysicalFactor,
    QualityCheck,
    QualityLimit,
    QualityResult,
    QualityStatus,
    UnitEligibility,
    UnitLot,
    UnitLotCheck,
    check_quality,
)
from ...cashflows.schedules.frequencies import ScheduleFrequency
from ..base import SwapInstrument, SwapLeg
from ..enums import LegKind, SettlementStyle
from ..exceptions import (
    InvalidSwapContractError,
    InvalidSwapQuantityError,
    SwapValidationError,
)
from ..pricing.common_pricing import requires_common_pricing
from ..pricing.conversion import split_price_unit
from ..schedules.periods import SeasonCycle

__all__ = [
    "ConvertedQuantity",
    "Measurement",
    "PhysicalFactor",
    "QualityCheck",
    "QualityLimit",
    "QualityResult",
    "QualityStatus",
    "SectorSwap",
    "UnitEligibility",
    "UnitLot",
    "UnitLotCheck",
    "check_quality",
    "convert_quantity",
    "unit_dimension",
    "unit_factor",
]

# A unit's dimension is found by converting it exactly to one reference unit.
_REFERENCE_UNITS = (("mass", "kg"), ("energy", "GJ"), ("volume", "L"), ("time", "h"))


def text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SwapValidationError(f"{name} is required")
    return value.strip()


def names(values, name: str) -> frozenset[str]:
    if isinstance(values, str):
        raise SwapValidationError(f"{name} is a collection of names, not one string")
    return frozenset(text(v, name) for v in values)


def decimal(value, name: str, *, positive: bool = False, allow_negative: bool = False) -> Decimal:
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (ArithmeticError, ValueError, TypeError) as exc:
        raise SwapValidationError(f"{name} must be a number") from exc
    if isinstance(value, float) or not result.is_finite():
        raise SwapValidationError(f"{name} must be an exact finite number (not a float)")
    if positive and result <= 0:
        raise SwapValidationError(f"{name} must be positive")
    if not allow_negative and result < 0:
        raise SwapValidationError(f"{name} must not be negative")
    return result


def unit_factor(source: str, target: str) -> tuple[Decimal, bool]:
    """The plain-unit factor from ``source`` to ``target`` and whether it is exact."""
    return _physical.unit_factor(source, target, error=InvalidSwapQuantityError)


def convert_quantity(quantity, from_unit: str, to_unit: str, factors: Iterable[PhysicalFactor] = ()):
    """Convert a quantity exactly, with a stated factor where a physical property is involved."""
    return _physical.convert_quantity(quantity, from_unit, to_unit, factors, error=InvalidSwapQuantityError)


def unit_dimension(unit: str | None) -> str | None:
    """``mass``, ``energy``, ``volume`` or ``time``; None for a unit this cannot place (a count, a day of hire)."""
    if not unit:
        return None
    for dimension, reference in _REFERENCE_UNITS:
        try:
            _physical.unit_factor(unit, reference, error=InvalidSwapQuantityError)
        except InvalidSwapQuantityError:
            continue
        return dimension
    return None


def price_quantity_unit(leg: SwapLeg) -> str | None:
    """The quantity unit a leg's price is quoted per (``bbl`` in ``USD/bbl``), or None for a bare currency."""
    unit = leg.price_rule.price_unit
    if unit is None:
        return None
    return split_price_unit(unit)[1]


def frequency_of(leg: SwapLeg) -> ScheduleFrequency | None:
    """The leg's schedule frequency, or None for a season cycle."""
    frequency = leg.schedule.frequency
    return None if isinstance(frequency, SeasonCycle) else frequency.frequency


@dataclass(frozen=True, slots=True, kw_only=True)
class SectorSwap:
    """Base of the sector wrappers: one generic swap plus the sector's own rules.

    Subclasses add fields and override :meth:`_check`. A check that fails
    raises :class:`InvalidSwapContractError` naming the swap and the sector.
    """

    sector: ClassVar[str] = "generic"

    swap: SwapInstrument

    def __post_init__(self):
        if not isinstance(self.swap, SwapInstrument):
            raise SwapValidationError(f"A {self.sector} swap wraps a SwapInstrument")
        self._check()

    def _check(self) -> None:  # overridden by sectors
        return None

    # -- the wrapped swap -------------------------------------------------------
    @property
    def instrument(self) -> SwapInstrument:
        return self.swap

    @property
    def instrument_id(self) -> str:
        return str(self.swap.instrument_id)

    def leg(self, leg_id) -> SwapLeg:
        return self.swap.leg(leg_id)

    @property
    def floating_legs(self) -> tuple[SwapLeg, ...]:
        return tuple(leg for leg in self.swap.legs if leg.kind in (LegKind.FLOATING, LegKind.FORMULA))

    @property
    def fixed_legs(self) -> tuple[SwapLeg, ...]:
        return tuple(leg for leg in self.swap.legs if leg.kind is LegKind.FIXED)

    @property
    def benchmark_ids(self) -> frozenset[str]:
        return frozenset(b.benchmark_id for leg in self.swap.legs for b in leg.benchmarks)

    # -- checks used by subclasses ---------------------------------------------
    def _fail(self, message: str) -> None:
        raise InvalidSwapContractError(f"{self.instrument_id} ({self.sector}): {message}")

    def _legs(self, leg_ids: Iterable | None) -> tuple[SwapLeg, ...]:
        if leg_ids is None:
            return tuple(self.swap.legs)
        found = []
        for leg_id in leg_ids:
            try:
                found.append(self.swap.leg(leg_id))
            except Exception:  # noqa: BLE001 - reported as a sector error
                self._fail(f"has no leg {leg_id}")
        return tuple(found)

    def _require_floating(self, why: str, *, count: int | None = None) -> tuple[SwapLeg, ...]:
        legs = self.floating_legs
        if not legs or (count is not None and len(legs) != count):
            wanted = "a floating leg" if count is None else f"{count} floating leg(s)"
            self._fail(f"{why} needs {wanted}; it has {len(legs)}")
        return legs

    def _require_averaging(self, why: str, legs: Iterable[SwapLeg] | None = None) -> None:
        for leg in self.floating_legs if legs is None else legs:
            rule = leg.price_rule
            averaged = rule.averaging is not None or (
                rule.formula is not None and all(c.averaging is not None for c in rule.formula.components))
            if not averaged:
                self._fail(f"{why}: leg {leg.leg_id} must average its fixings over the period")

    def _require_single_fixing(self, why: str, legs: Iterable[SwapLeg] | None = None) -> None:
        for leg in self.floating_legs if legs is None else legs:
            if leg.price_rule.averaging is not None:
                self._fail(f"{why}: leg {leg.leg_id} settles on one published price, not an average")

    def _require_common_pricing(self, why: str) -> None:
        if requires_common_pricing(self.swap) and self.swap.conventions.common_pricing is None:
            self._fail(f"{why} averages several benchmarks; state whether common pricing applies")

    def _require_frequency(self, why: str, frequencies: Iterable[ScheduleFrequency],
                           legs: Iterable[SwapLeg] | None = None) -> None:
        allowed = tuple(ScheduleFrequency(f) for f in frequencies)
        for leg in self.floating_legs if legs is None else legs:
            frequency = frequency_of(leg)
            if frequency not in allowed:
                names_ = " or ".join(f.value for f in allowed)
                self._fail(f"{why}: leg {leg.leg_id} has {frequency or 'seasonal'} periods, not {names_}")

    def _require_dimension(self, why: str, dimension: str, legs: Iterable[SwapLeg] | None = None) -> None:
        for leg in self._legs(None) if legs is None else legs:
            if leg.quantity_rule.monetary:
                continue
            unit = leg.quantity_rule.unit
            if unit_dimension(unit) != dimension:
                self._fail(f"{why}: leg {leg.leg_id} measures volume in {unit}, not a {dimension} unit")

    def _require_price_conversion(self, why: str, legs: Iterable[SwapLeg] | None = None) -> None:
        """Every leg whose price unit differs from its quantity unit converts exactly or with a stated factor."""
        for leg in self._legs(None) if legs is None else legs:
            priced_per = price_quantity_unit(leg)
            unit = leg.quantity_rule.unit
            if priced_per is None or leg.quantity_rule.monetary or priced_per == unit:
                continue
            try:
                convert_quantity(Decimal(1), unit, priced_per, leg.price_rule.conversion_factors)
            except InvalidSwapQuantityError as exc:
                self._fail(f"{why}: leg {leg.leg_id} is priced per {priced_per} on a volume in {unit}; "
                           f"state the factor ({exc})")

    def _require_cash(self, why: str) -> None:
        if self.swap.settlement_terms.settlement_style is not SettlementStyle.CASH:
            self._fail(f"{why} is cash-settled")

    def _require_benchmarks(self, ids: Mapping[str, str]) -> None:
        """Each named benchmark (role -> id) is priced by some leg of the swap."""
        for role, benchmark_id in ids.items():
            if benchmark_id not in self.benchmark_ids:
                self._fail(f"the {role} benchmark {benchmark_id} is not priced by any leg")
