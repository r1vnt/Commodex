"""Sector-neutral physical terms shared by every commodity instrument family.

* quality limits checked against supplied measurements, where a missing
  measurement is reported as missing, never as a pass;
* quantity conversion: a pure change of unit is derived exactly, while a
  change needing a physical property (density, heat or energy content)
  uses a stated factor with its source;
* eligibility of certificate-like units (vintage, programme, project,
  registry).

Families pass their own error class where a caller expects one.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from ..exceptions import InstrumentValidationError, InvalidInstrumentQuantityError
from .batch import exact_decimal_of, exact_factor

__all__ = [
    "ConvertedQuantity",
    "Measurement",
    "PhysicalFactor",
    "QualityCheck",
    "QualityLimit",
    "QualityResult",
    "QualityStatus",
    "UnitEligibility",
    "UnitLot",
    "UnitLotCheck",
    "check_quality",
    "convert_quantity",
    "unit_factor",
]


def _exact(value, name: str, *, positive: bool = False, allow_zero: bool = True) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal, str)):
        raise InstrumentValidationError(f"{name} must be exact (int, Decimal or str), not {type(value).__name__}")
    try:
        result = Decimal(value)
    except ArithmeticError as error:
        raise InstrumentValidationError(f"{name} is not a number") from error
    if not result.is_finite():
        raise InstrumentValidationError(f"{name} must be finite")
    if positive and (result < 0 or (result == 0 and not allow_zero)):
        raise InstrumentValidationError(f"{name} must be positive")
    return result


def text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InstrumentValidationError(f"{name} is required")
    return value.strip()


def names(values, name: str) -> frozenset[str]:
    if isinstance(values, str):
        raise InstrumentValidationError(f"{name} is a collection of names, not one string")
    return frozenset(text(v, name) for v in values)


# -- quality --------------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class Measurement:
    """A supplied measurement of one quality parameter."""

    parameter: str
    value: Decimal
    unit: str
    source: str = ""
    measured_on: date | None = None

    def __post_init__(self):
        object.__setattr__(self, "parameter", text(self.parameter, "parameter"))
        object.__setattr__(self, "unit", text(self.unit, "unit"))
        object.__setattr__(self, "value", _exact(self.value, self.parameter))


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityLimit:
    """An inclusive lower and/or upper limit on one parameter, with its source."""

    parameter: str
    unit: str
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    source: str = "contract specification"

    def __post_init__(self):
        object.__setattr__(self, "parameter", text(self.parameter, "parameter"))
        object.__setattr__(self, "unit", text(self.unit, "unit"))
        for name in ("minimum", "maximum"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _exact(getattr(self, name), name))
        if self.minimum is None and self.maximum is None:
            raise InstrumentValidationError(f"Limit on {self.parameter} states a minimum or a maximum")
        if self.minimum is not None and self.maximum is not None and self.maximum < self.minimum:
            raise InstrumentValidationError(f"Limit on {self.parameter}: maximum below minimum")


class QualityStatus(StrEnum):
    WITHIN = "within"
    OUTSIDE = "outside"
    MISSING = "missing"  # no measurement supplied; never treated as a pass
    WRONG_UNIT = "wrong_unit"  # measured in another unit; not converted silently


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityCheck:
    limit: QualityLimit
    status: QualityStatus
    measurement: Measurement | None = None
    note: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityResult:
    checks: tuple[QualityCheck, ...]

    @property
    def passed(self) -> bool:
        """True only when every limit was measured and met."""
        return all(c.status is QualityStatus.WITHIN for c in self.checks)

    @property
    def complete(self) -> bool:
        return not self.missing

    @property
    def missing(self) -> tuple[str, ...]:
        return tuple(c.limit.parameter for c in self.checks if c.status is QualityStatus.MISSING)

    @property
    def failures(self) -> tuple[QualityCheck, ...]:
        return tuple(c for c in self.checks if c.status in (QualityStatus.OUTSIDE, QualityStatus.WRONG_UNIT))


def check_quality(limits: Iterable[QualityLimit], measurements: Iterable[Measurement]) -> QualityResult:
    """Each limit against the supplied measurement of its parameter."""
    by_parameter: dict[str, Measurement] = {}
    for m in measurements:
        if m.parameter in by_parameter:
            raise InstrumentValidationError(f"Two measurements of {m.parameter}; supply one")
        by_parameter[m.parameter] = m
    checks = []
    for limit in limits:
        m = by_parameter.get(limit.parameter)
        if m is None:
            checks.append(QualityCheck(limit=limit, status=QualityStatus.MISSING, note="no measurement supplied"))
        elif m.unit != limit.unit:
            checks.append(QualityCheck(limit=limit, status=QualityStatus.WRONG_UNIT, measurement=m,
                                       note=f"measured in {m.unit}, limit in {limit.unit}"))
        else:
            low = limit.minimum is not None and m.value < limit.minimum
            high = limit.maximum is not None and m.value > limit.maximum
            note = "below minimum" if low else "above maximum" if high else ""
            checks.append(QualityCheck(limit=limit, measurement=m, note=note,
                                       status=QualityStatus.OUTSIDE if low or high else QualityStatus.WITHIN))
    return QualityResult(checks=tuple(checks))


# -- quantity conversion ------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalFactor:
    """A stated conversion needing a physical property: ``to_unit`` per ``from_unit``.

    For example a density of 0.745 t per m3, or a heat content of 5.8 MMBtu
    per bbl. The factor is configuration with its source; it is never derived.
    """

    from_unit: str
    to_unit: str
    factor: Decimal
    source: str
    kind: str = "physical property"  # density, heat content, energy content, ...

    def __post_init__(self):
        object.__setattr__(self, "from_unit", text(self.from_unit, "from_unit"))
        object.__setattr__(self, "to_unit", text(self.to_unit, "to_unit"))
        object.__setattr__(self, "source", text(self.source, "source"))
        object.__setattr__(self, "factor", _exact(self.factor, "factor", positive=True, allow_zero=False))


@dataclass(frozen=True, slots=True, kw_only=True)
class ConvertedQuantity:
    value: Decimal
    unit: str
    exact: bool  # False when a step had no finite decimal form (rounded to 28 digits)
    steps: tuple[str, ...] = field(default=())


def unit_factor(source: str, target: str, *, error: type[Exception] = InvalidInstrumentQuantityError
                ) -> tuple[Decimal, bool]:
    """Targets per source for a pure change of unit, and whether it is exact.

    Raises ``error`` when the units measure different things (mass and
    volume, volume and energy).
    """
    if source == target:
        return Decimal(1), True
    fraction = exact_factor(source, target, error=error)
    value = exact_decimal_of(fraction)
    return value, value == fraction


def convert_quantity(quantity, from_unit: str, to_unit: str, factors: Iterable[PhysicalFactor] = (), *,
                     error: type[Exception] = InvalidInstrumentQuantityError) -> ConvertedQuantity:
    """``quantity`` in ``to_unit``: by a pure unit change, else through one stated physical factor.

    A physical factor may be used in either direction, with pure unit
    changes on either side of it (for example barrels to cubic metres, then
    a density in tonnes per cubic metre).
    """
    quantity = _exact(quantity, "quantity")
    try:
        factor, exact = unit_factor(from_unit, to_unit)
        return ConvertedQuantity(value=quantity * factor, unit=to_unit, exact=exact,
                                 steps=(f"{from_unit} -> {to_unit}: x {factor}",))
    except InvalidInstrumentQuantityError:
        pass
    for f in factors:
        for src, dst, value, label in ((f.from_unit, f.to_unit, f.factor, f"x {f.factor}"),
                                       (f.to_unit, f.from_unit, None, f"/ {f.factor}")):
            try:
                before, exact_before = unit_factor(from_unit, src)
                after, exact_after = unit_factor(dst, to_unit)
            except InvalidInstrumentQuantityError:
                continue
            converted = quantity * before
            exact = exact_before and exact_after
            if value is None:  # inverse of the stated factor
                result = converted / f.factor
                exact = exact and exact_decimal_of_ratio(converted, f.factor) == result
            else:
                result = converted * value
            steps = (f"{from_unit} -> {src}: x {before}", f"{src} -> {dst}: {label} ({f.kind}, {f.source})",
                     f"{dst} -> {to_unit}: x {after}")
            return ConvertedQuantity(value=result * after, unit=to_unit, exact=exact, steps=steps)
    raise error(
        f"Converting {from_unit} to {to_unit} needs a physical factor (density, heat or energy content); "
        "state it with its source")


def exact_decimal_of_ratio(numerator: Decimal, denominator: Decimal) -> Decimal:
    """numerator / denominator if it has a finite decimal form, else NaN (so comparisons fail)."""
    fraction = Fraction(numerator) / Fraction(denominator)
    value = exact_decimal_of(fraction)
    return value if value == fraction else Decimal("NaN")


# -- eligibility of certificate-like units ------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class UnitLot:
    """A lot of allowances, offsets or certificates proposed for delivery."""

    quantity: Decimal
    vintage: int | None = None
    programme: str | None = None
    project_id: str | None = None
    project_type: str | None = None
    registry_id: str | None = None
    serial_range: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "quantity", _exact(self.quantity, "quantity", positive=True,
                                                           allow_zero=False))
        if self.vintage is not None and type(self.vintage) is not int:
            raise InstrumentValidationError("vintage is a year")


@dataclass(frozen=True, slots=True, kw_only=True)
class UnitLotCheck:
    lot: UnitLot
    eligible: bool
    missing: tuple[str, ...] = ()  # attributes the rules restrict but the lot does not state
    reasons: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return not self.missing


@dataclass(frozen=True, slots=True, kw_only=True)
class UnitEligibility:
    """Which units may be delivered. An empty set means "not restricted"."""

    vintages: frozenset[int] = frozenset()
    first_vintage: int | None = None
    last_vintage: int | None = None
    programmes: frozenset[str] = frozenset()
    project_ids: frozenset[str] = frozenset()
    project_types: frozenset[str] = frozenset()
    excluded_projects: frozenset[str] = frozenset()
    registry_id: str | None = None
    source: str = "contract specification"

    def __post_init__(self):
        object.__setattr__(self, "vintages", frozenset(self.vintages))
        if any(type(v) is not int for v in self.vintages):
            raise InstrumentValidationError("vintages are years")
        for name in ("programmes", "project_ids", "project_types", "excluded_projects"):
            object.__setattr__(self, name, names(getattr(self, name), name))
        if self.first_vintage is not None and self.last_vintage is not None \
                and self.last_vintage < self.first_vintage:
            raise InstrumentValidationError("last_vintage is before first_vintage")

    def vintage_allowed(self, vintage: int) -> bool:
        if self.vintages and vintage not in self.vintages:
            return False
        if self.first_vintage is not None and vintage < self.first_vintage:
            return False
        return not (self.last_vintage is not None and vintage > self.last_vintage)

    @property
    def restricts_vintage(self) -> bool:
        return bool(self.vintages) or self.first_vintage is not None or self.last_vintage is not None

    def check(self, lot: UnitLot) -> UnitLotCheck:
        missing, reasons = [], []

        def restricted(value, allowed, name):
            if not allowed:
                return
            if value is None:
                missing.append(name)
            elif value not in allowed:
                reasons.append(f"{name} {value} is not eligible")

        if self.restricts_vintage:
            if lot.vintage is None:
                missing.append("vintage")
            elif not self.vintage_allowed(lot.vintage):
                reasons.append(f"vintage {lot.vintage} is not eligible")
        restricted(lot.programme, self.programmes, "programme")
        restricted(lot.project_id, self.project_ids, "project")
        restricted(lot.project_type, self.project_types, "project type")
        if lot.project_id is not None and lot.project_id in self.excluded_projects:
            reasons.append(f"project {lot.project_id} is excluded")
        if self.registry_id is not None:
            if lot.registry_id is None:
                missing.append("registry")
            elif lot.registry_id != self.registry_id:
                reasons.append(f"registry {lot.registry_id} is not {self.registry_id}")
        return UnitLotCheck(lot=lot, eligible=not missing and not reasons, missing=tuple(missing),
                            reasons=tuple(reasons))
