"""Explicit physical and commercial transformations. Percentages use percentage points."""

from dataclasses import replace

from ....core.calendar.types import TimeInterval
from ....core.conventions.day_count.delivery import count_delivery_hours
from ....core.conventions.day_count.intraday import intraday_exposure
from ....core.units import Q_
from ....core.units.analytical_basis import normalize_mass_to_moisture
from ....core.units.assays.metals.precious_metals import BullionAssay
from ....core.units.conversions import convert, extract_contained_metal
from ...cashflows.money import _exact_decimal
from ...observables.quantities.energy_equivalent import convert_quantity_to_energy_equivalent
from ...observables.quantities.types import MeasurementBasis, QuantityReferenceConditions, QuantityStage
from ...observables.types import ObservationWindow
from ..exceptions import SpotValidationError
from .measured import derived


def _dimension(quantity, unit):
    if not quantity.is_compatible_with(unit):
        raise SpotValidationError(f"Expected units compatible with {unit}")


def energy_from_heating_value(record, *, heating_value, energy_unit, per_unit, calorific_basis, target_unit):
    """Convert LNG or gas on the specified mass or volume and heating-value basis."""
    value = _exact_decimal(heating_value, "heating value")
    _dimension(Q_(1, energy_unit), "joule")
    _dimension(Q_(1, target_unit), "joule")
    denominator = Q_(1, per_unit)
    if not (denominator.is_compatible_with("kg") or denominator.is_compatible_with("m^3")
            or any(key.startswith("[standard_gas_volume") for key in denominator.dimensionality)):
        raise SpotValidationError("Heating value requires a mass or volume denominator")
    if denominator.is_compatible_with("m^3") and record.measurement_basis == MeasurementBasis.STANDARD_CONDITIONS:
        conditions = record.reference_conditions
        if not conditions or not (conditions.standard_id or conditions.core_conditions):
            raise SpotValidationError("Standard volume requires explicit reference conditions")
    result = convert_quantity_to_energy_equivalent(
        record, heating_value=value, heating_value_energy_unit=energy_unit,
        heating_value_denominator_unit=per_unit, target_energy_unit=target_unit,
        calorific_basis=calorific_basis,
    )
    return replace(derived(record, result.quantity, QuantityStage.PAYABLE, rule="heating_value",
                           basis=MeasurementBasis.ENERGY_EQUIVALENT, heating_value=value,
                           heating_value_unit=f"{energy_unit}/{per_unit}", calorific_basis=str(calorific_basis)),
                   reference_conditions=result.reference_conditions)


def mass_from_volume(record, *, density, density_unit, target_unit):
    """Density must apply to the reported volume at the supplied reference conditions."""
    _dimension(record.quantity, "m^3")
    rho = Q_(_exact_decimal(density, "density"), density_unit)
    _dimension(rho, "kg/m^3")
    if rho.magnitude <= 0:
        raise SpotValidationError("Density must be positive")
    result = convert(record.quantity * rho, target_unit)
    conditions = replace(record.reference_conditions or QuantityReferenceConditions(),
                         density=rho.magnitude, density_unit=density_unit)
    return replace(derived(record, result, QuantityStage.PAYABLE, rule="density", basis=MeasurementBasis.MASS),
                   reference_conditions=conditions)


def power_to_energy(record, *, period, target_unit):
    """Integrate a constant eligible rate over one UTC interval or a Calendar delivery schedule."""
    _dimension(record.quantity, "MW")
    if isinstance(period, TimeInterval):
        hours = intraday_exposure(period.start, period.end).hours
        window = ObservationWindow(start=period.start.value, end=period.end.value)
        if record.measurement_interval and record.measurement_interval != window:
            raise SpotValidationError("Power measurement interval mismatch")
    else:
        hours = count_delivery_hours(period)
        window = record.measurement_interval
    quantity = convert(record.quantity * Q_(hours, "hour"), target_unit)
    return replace(derived(record, quantity, QuantityStage.PAYABLE, rule="delivery_duration",
                           basis=MeasurementBasis.ENERGY_EQUIVALENT, elapsed_hours=hours),
                   measurement_interval=window)


def moisture_adjusted_weight(record, *, actual_moisture_pct, base_moisture_pct, allow_moisture_gain, target_unit):
    if type(allow_moisture_gain) is not bool:
        raise SpotValidationError("Explicit moisture gain policy required")
    actual = _exact_decimal(actual_moisture_pct, "actual moisture")
    base = _exact_decimal(base_moisture_pct, "base moisture")
    quantity = normalize_mass_to_moisture(
        record.quantity, actual_moisture_pct=actual, base_moisture_pct=base,
        allow_moisture_gain=allow_moisture_gain, target_unit=target_unit,
    )
    return derived(record, quantity, QuantityStage.PAYABLE, rule="moisture_adjustment",
                   basis=MeasurementBasis.NET, actual_moisture_pct=actual, base_moisture_pct=base,
                   allow_moisture_gain=allow_moisture_gain)


grain_weight = moisture_adjusted_weight


def payable_metal(record, *, grade_pct, payable_fraction, target_unit):
    if record.measurement_basis != MeasurementBasis.DRY:
        raise SpotValidationError("Payable metal requires an explicitly dry input")
    grade = _exact_decimal(grade_pct, "grade percentage")
    factor = _exact_decimal(payable_fraction, "payable fraction")
    if not 0 <= factor <= 1:
        raise SpotValidationError("Invalid payable fraction")
    metal = extract_contained_metal(record.quantity, grade, target_unit=target_unit)
    return derived(record, metal * factor, QuantityStage.PAYABLE, rule="contained_metal",
                   basis=MeasurementBasis.NET, grade_pct=grade, payable_fraction=factor)


def fine_metal(record, *, assay: BullionAssay, target_unit):
    if not isinstance(assay, BullionAssay):
        raise SpotValidationError("Expected a bullion assay")
    fine = convert(assay.gross_to_payable_fine(record.quantity), target_unit)
    return derived(record, fine, QuantityStage.PAYABLE, rule="bullion_assay", basis=MeasurementBasis.NET,
                   assay=assay.name, primary_metal=assay.primary_metal, fineness=str(assay.fineness),
                   payable_factor=str(assay.payable_factor))
