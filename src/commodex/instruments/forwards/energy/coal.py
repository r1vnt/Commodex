"""Coal forwards: thermal and metallurgical tonnage with moisture and calorific adjustments.

* Tonnage is a mass. With :class:`MoistureTerms`, the payable tonnage is the
  measured mass restated to the contractual base moisture, using the core
  analytical-basis conversion; whether moisture gain is credited is an
  explicit term.
* A :class:`CalorificAdjustment` moves the price with the delivered
  calorific value, either pro rata or in fixed steps, on a stated reporting
  basis (for example net as received). Values on another basis are refused,
  not converted silently. Below the rejection value the cargo is flagged as
  rejectable instead of priced.
* Ash, sulphur, volatile matter and coking properties are
  :class:`QualityLimit` records.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from enum import StrEnum

from ....core.conventions.quantity.tolerances import QuantityToleranceRule
from ....core.units import Q_
from ....core.units.analytical_basis import normalize_mass_to_moisture
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.energy.coal import CoalType
from ..delivery.cargo import CargoTerms
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from ..quantities.tolerances import check_tolerance
from .common import EnergyForward, QualityLimit, check_quality, is_mass

__all__ = [
    "CalorificAdjustment",
    "CalorificMethod",
    "CalorificResult",
    "CoalForward",
    "CoalReportingBasis",
    "CoalType",
    "MoistureTerms",
]


class CoalReportingBasis(StrEnum):
    NET_AS_RECEIVED = "net_as_received"
    GROSS_AS_RECEIVED = "gross_as_received"
    GROSS_AIR_DRIED = "gross_air_dried"
    GROSS_DRY = "gross_dry"


class CalorificMethod(StrEnum):
    PRO_RATA = "pro_rata"
    STEPPED = "stepped"


@dataclass(frozen=True, slots=True)
class CalorificResult:
    unit_price: Decimal | None
    factor: Decimal | None
    rejectable: bool
    reason: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class CalorificAdjustment:
    """Price moves with calorific value relative to ``base_value``.

    PRO_RATA: ``price x actual / base``, rounded to ``places`` decimals.
    STEPPED: ``price + whole steps x amount_per_step``, where only complete
    ``step`` units of difference count, in either direction.
    """

    base_value: Decimal
    unit: str
    basis: CoalReportingBasis
    method: CalorificMethod = CalorificMethod.PRO_RATA
    step: Decimal | None = None
    amount_per_step: Decimal | None = None
    rejection_below: Decimal | None = None
    places: int = 4

    def __post_init__(self):
        object.__setattr__(self, "base_value", _exact_decimal(self.base_value, "base calorific value"))
        object.__setattr__(self, "basis", CoalReportingBasis(self.basis))
        object.__setattr__(self, "method", CalorificMethod(self.method))
        _text(self.unit, "calorific unit")
        if self.base_value <= 0:
            raise ForwardValidationError("The base calorific value must be positive")
        stepped = self.method is CalorificMethod.STEPPED
        if stepped != (self.step is not None and self.amount_per_step is not None):
            raise ForwardValidationError("A stepped adjustment needs its step and amount per step (and only then)")
        if stepped:
            object.__setattr__(self, "step", _exact_decimal(self.step, "step"))
            object.__setattr__(self, "amount_per_step", _exact_decimal(self.amount_per_step, "amount per step"))
            if self.step <= 0:
                raise ForwardValidationError("A calorific step must be positive")
        if self.rejection_below is not None:
            object.__setattr__(self, "rejection_below", _exact_decimal(self.rejection_below, "rejection value"))
        if type(self.places) is not int or self.places < 0:
            raise ForwardValidationError("Rounding places must be a non-negative whole number")

    def adjust(self, unit_price, actual, *, basis: CoalReportingBasis) -> CalorificResult:
        if CoalReportingBasis(basis) is not self.basis:
            raise ForwardValidationError(f"Calorific value reported {basis}, but the contract uses {self.basis.value}")
        actual = _exact_decimal(actual, "calorific value")
        price = _exact_decimal(unit_price, "unit price")
        if self.rejection_below is not None and actual < self.rejection_below:
            return CalorificResult(None, None, True, f"calorific value {actual} is below {self.rejection_below}")
        if self.method is CalorificMethod.PRO_RATA:
            factor = actual / self.base_value
            exponent = Decimal(1).scaleb(-self.places)
            return CalorificResult((price * factor).quantize(exponent, ROUND_HALF_UP), factor, False)
        steps = ((actual - self.base_value) / self.step).to_integral_value(rounding=ROUND_DOWN)
        return CalorificResult(price + steps * self.amount_per_step, None, False)


@dataclass(frozen=True, slots=True, kw_only=True)
class MoistureTerms:
    base_moisture_pct: Decimal
    allow_moisture_gain: bool

    def __post_init__(self):
        object.__setattr__(self, "base_moisture_pct", _exact_decimal(self.base_moisture_pct, "base moisture"))
        if type(self.allow_moisture_gain) is not bool:
            raise ForwardValidationError("State explicitly whether moisture gain is credited")
        if not 0 <= self.base_moisture_pct < 100:
            raise ForwardValidationError("Base moisture is a percentage below 100")

    def payable(self, measured: QuantityAmount, actual_moisture_pct) -> QuantityAmount:
        quantity = normalize_mass_to_moisture(
            Q_(measured.magnitude, measured.unit), actual_moisture_pct=_exact_decimal(actual_moisture_pct, "moisture"),
            base_moisture_pct=self.base_moisture_pct, allow_moisture_gain=self.allow_moisture_gain,
            target_unit=measured.unit,
        )
        return QuantityAmount(_exact_decimal(quantity.magnitude, "payable tonnage"), measured.unit)


@dataclass(frozen=True, slots=True, kw_only=True)
class CoalForward(EnergyForward):
    coal_type: CoalType
    calorific: CalorificAdjustment | None = None
    moisture: MoistureTerms | None = None
    quality_limits: tuple[QualityLimit, ...] = ()
    cargo: CargoTerms | None = None
    tolerance: QuantityToleranceRule | None = None

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "coal_type", CoalType(self.coal_type))
        object.__setattr__(self, "quality_limits", tuple(self.quality_limits))
        if self.calorific is not None and not isinstance(self.calorific, CalorificAdjustment):
            raise ForwardValidationError("Expected a calorific adjustment")
        if self.moisture is not None and not isinstance(self.moisture, MoistureTerms):
            raise ForwardValidationError("Expected moisture terms")
        if any(not isinstance(limit, QualityLimit) for limit in self.quality_limits):
            raise ForwardValidationError("Expected quality limits")
        if self.cargo is not None:
            self.require_physical("Coal cargo terms")
            if not isinstance(self.cargo, CargoTerms) or self.cargo.instrument_id != self.instrument.instrument_id:
                raise ForwardValidationError("Expected this forward's cargo terms")
            if self.tolerance is not None:
                raise ForwardValidationError("A cargo's tolerance belongs in its cargo terms")
        if self.tolerance is not None and not isinstance(self.tolerance, QuantityToleranceRule):
            raise ForwardValidationError("Expected a quantity tolerance rule")
        self.require_price_basis("kg")
        self.require_quantity_unit(is_mass, "a mass (tonnage)")

    def payable_tonnage(self, measured: QuantityAmount, *, actual_moisture_pct=None) -> QuantityAmount:
        if self.moisture is None:
            return measured
        if actual_moisture_pct is None:
            raise ForwardValidationError("Payable tonnage needs the measured moisture")
        return self.moisture.payable(measured, actual_moisture_pct)

    def calorific_price(self, unit_price, actual, *, basis) -> CalorificResult:
        if self.calorific is None:
            raise ForwardValidationError("No calorific value adjustment is agreed")
        return self.calorific.adjust(unit_price, actual, basis=basis)

    def check_quality(self, measurements):
        return check_quality(self.quality_limits, measurements)

    def check_tonnage(self, actual: QuantityAmount):
        if self.cargo is not None:
            return check_tolerance(self.cargo.expected_quantity, actual, self.cargo.tolerance)
        nominal = QuantityAmount(self.instrument.quantity_terms.quantity, self.quantity_unit)
        return check_tolerance(nominal, actual, self.tolerance)
