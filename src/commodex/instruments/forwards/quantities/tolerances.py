"""Quantity tolerances and cargo-based quantities.

Tolerance bands reuse the conventions layer's :class:`QuantityToleranceRule`
(percentage and absolute limits, option holder), applied to
:class:`QuantityAmount` values so units are checked. A cargo programme keeps
each cargo's nominal quantity and tolerance separately; its band is the sum
of the cargo bands, not a tolerance applied to the programme total.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ....core.conventions.quantity.tolerances import (
    QuantityToleranceRule,
    compute_tolerance_bounds,
)
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .fixed import QuantityAmount

__all__ = [
    "CargoCheck",
    "CargoProgramme",
    "CargoQuantity",
    "ToleranceBand",
    "ToleranceCheck",
    "check_tolerance",
    "tolerance_band",
]


@dataclass(frozen=True, slots=True)
class ToleranceBand:
    nominal: QuantityAmount
    minimum: QuantityAmount
    maximum: QuantityAmount
    option_holder: str | None = None

    def contains(self, amount: QuantityAmount) -> bool:
        return self.minimum.exact <= self.nominal.compatible(amount).exact <= self.maximum.exact


@dataclass(frozen=True, slots=True)
class ToleranceCheck:
    band: ToleranceBand
    actual: QuantityAmount
    within: bool
    shortfall: QuantityAmount
    excess: QuantityAmount

    @property
    def variance(self) -> QuantityAmount:
        return self.actual - self.band.nominal


def tolerance_band(nominal: QuantityAmount, rule: QuantityToleranceRule | None) -> ToleranceBand:
    """The minimum and maximum allowed around ``nominal``; no rule means no tolerance."""
    if not isinstance(nominal, QuantityAmount) or nominal.magnitude < 0:
        raise ForwardValidationError("The nominal quantity must be a non-negative QuantityAmount")
    if rule is None:
        return ToleranceBand(nominal, nominal, nominal)
    if not isinstance(rule, QuantityToleranceRule):
        raise ForwardValidationError("Expected a QuantityToleranceRule")
    if rule.quantity_unit and rule.quantity_unit != nominal.unit:
        raise ForwardValidationError(
            f"The tolerance is stated in {rule.quantity_unit}; convert the nominal from {nominal.unit} first")
    bounds = compute_tolerance_bounds(nominal.magnitude, rule)
    return ToleranceBand(nominal, QuantityAmount(bounds.min_quantity, nominal.unit),
                         QuantityAmount(bounds.max_quantity, nominal.unit), bounds.option_holder.value)


def _check(band: ToleranceBand, actual: QuantityAmount) -> ToleranceCheck:
    band.nominal.compatible(actual)
    zero = QuantityAmount.zero(actual.unit)
    shortfall = band.minimum - actual if actual.exact < band.minimum.exact else zero
    excess = actual - band.maximum if actual.exact > band.maximum.exact else zero
    return ToleranceCheck(band, actual, shortfall.is_zero() and excess.is_zero(), shortfall, excess)


def check_tolerance(nominal: QuantityAmount, actual: QuantityAmount,
                    rule: QuantityToleranceRule | None) -> ToleranceCheck:
    """Whether ``actual`` is inside the band, and by how much it falls short or exceeds it."""
    return _check(tolerance_band(nominal, rule), actual)


@dataclass(frozen=True, slots=True)
class CargoQuantity:
    cargo_id: str
    nominal: QuantityAmount
    tolerance: QuantityToleranceRule | None = None

    def __post_init__(self):
        object.__setattr__(self, "cargo_id", _text(self.cargo_id, "cargo_id"))
        tolerance_band(self.nominal, self.tolerance)

    @property
    def band(self) -> ToleranceBand:
        return tolerance_band(self.nominal, self.tolerance)


@dataclass(frozen=True, slots=True)
class CargoCheck:
    checks: dict[str, ToleranceCheck]
    pending: tuple[str, ...]
    unknown: tuple[str, ...]

    @property
    def all_within(self) -> bool:
        return not self.pending and not self.unknown and all(c.within for c in self.checks.values())


@dataclass(frozen=True, slots=True)
class CargoProgramme:
    """Per-cargo quantities and tolerances in one unit."""

    cargoes: tuple[CargoQuantity, ...]

    def __post_init__(self):
        cargoes = tuple(self.cargoes)
        if not cargoes or not all(isinstance(c, CargoQuantity) for c in cargoes):
            raise ForwardValidationError("A cargo programme needs CargoQuantity records")
        if len({c.cargo_id for c in cargoes}) != len(cargoes):
            raise ForwardValidationError("Cargo ids must be unique")
        if len({c.nominal.unit for c in cargoes}) != 1:
            raise ForwardValidationError("Cargo quantities must share one unit")
        object.__setattr__(self, "cargoes", cargoes)

    @property
    def unit(self) -> str:
        return self.cargoes[0].nominal.unit

    def _total(self, values: Iterable[QuantityAmount]) -> QuantityAmount:
        total = QuantityAmount.zero(self.unit)
        for value in values:
            total = total + value
        return total

    @property
    def nominal_total(self) -> QuantityAmount:
        return self._total(c.nominal for c in self.cargoes)

    @property
    def band(self) -> ToleranceBand:
        """The programme band: the sum of each cargo's own band."""
        bands = [c.band for c in self.cargoes]
        return ToleranceBand(self.nominal_total, self._total(b.minimum for b in bands),
                             self._total(b.maximum for b in bands))

    def check(self, actuals: Mapping[str, QuantityAmount]) -> CargoCheck:
        """Check loaded or discharged quantities by cargo; cargoes without a figure stay pending."""
        known = {c.cargo_id for c in self.cargoes}
        checks = {c.cargo_id: _check(c.band, actuals[c.cargo_id]) for c in self.cargoes if c.cargo_id in actuals}
        pending = tuple(c.cargo_id for c in self.cargoes if c.cargo_id not in actuals)
        unknown = tuple(sorted(set(actuals) - known))
        return CargoCheck(checks, pending, unknown)
