"""Unit-aware dimensional mathematics built directly on Commodex Core Units (Section 5.3).

Enforces:
- ``USD/bbl * bbl -> USD``
- ``EUR/MWh * MWh -> EUR``
- ``MW * hours -> MWh`` (and kW*h -> kWh, GW*h -> GWh, W*h -> Wh)
- ``USD/tonne + USD/tonne -> USD/tonne`` (compatible addition)
- ``USD/bbl + EUR/MWh -> DimensionalError`` (reject unless explicitly normalised)
- ``USD/tonne / USD/tonne -> dimensionless (1)`` (and compatible conversions like ``USD/tonne / USD/kg -> 1``)
- ``exp(dimensional)`` / ``ln(dimensional) -> DimensionalError`` (reject unless dimensionless)
"""

from __future__ import annotations

from .types import PrimitiveDivisionByZeroError

from decimal import Decimal
from typing import Any

from ....core.units import registry as unit_registry
from ....core.units.conversions import convert as core_convert
from .types import DimensionalError, DimensionalValue, PrimitiveDomainError

__all__ = (
    "validate_unit_string",
    "is_dimensionless_unit",
    "are_units_compatible",
    "convert_dimensional_value",
    "align_compatible_pair",
    "multiply_dimensional",
    "divide_dimensional",
    "power_dimensional",
    "require_dimensionless",
)

# Canonical simplifications for common energy/power*time compound units
_POWER_TIME_TO_ENERGY: tuple[tuple[str, str, str], ...] = (
    ("megawatt", "hour", "MWh"),
    ("kilowatt", "hour", "kWh"),
    ("gigawatt", "hour", "GWh"),
    ("watt", "hour", "Wh"),
)


def _parse_unit(unit_str: str) -> Any:
    try:
        return unit_registry.parse_unit(unit_str)
    except Exception as exc:
        raise DimensionalError(f"Invalid unit {unit_str!r}: {exc}") from exc


def validate_unit_string(unit_str: str) -> None:
    """Validate that ``unit_str`` is a valid Core Units expression."""
    _parse_unit(unit_str)


def is_dimensionless_unit(unit_str: str) -> bool:
    """Return True iff ``unit_str`` has dimensionless Pint dimensionality."""
    u = _parse_unit(unit_str)
    return bool(u.dimensionless)


def are_units_compatible(unit_a: str, unit_b: str) -> bool:
    """Return True iff ``unit_a`` and ``unit_b`` share identical Core Units dimensionality."""
    ua = _parse_unit(unit_a)
    ub = _parse_unit(unit_b)
    return bool(ua.dimensionality == ub.dimensionality)


def _mag_to_decimal(mag: Any) -> Decimal:
    if isinstance(mag, Decimal):
        dec = mag
    elif isinstance(mag, int) and not isinstance(mag, bool):
        dec = Decimal(mag)
    else:
        # Clean float residuals from Pint internal factors when needed
        dec = Decimal(str(mag))
    if not dec.is_finite():
        raise PrimitiveDomainError("Non-finite magnitude produced during dimensional calculation")
    return dec


def _format_reduced_unit(pint_qty: Any) -> tuple[Decimal, str]:
    """Reduce a Pint Quantity into a clean canonical ``(Decimal, unit_str)`` pair."""
    reduced = pint_qty.to_reduced_units()
    units_obj = reduced.units

    if units_obj.dimensionless:
        # Convert any residual dimensionless scaling (e.g. kg/tonne = 0.001) into the magnitude
        base_q = reduced.to_base_units()
        return _mag_to_decimal(base_q.magnitude), "1"

    # Simplify any expression whose net dimensionality is a pure single currency
    # (e.g. USD/MWh * MW * hours -> USD, EUR/tonne * kg -> EUR)
    dim_map = dict(reduced.dimensionality)
    if len(dim_map) == 1:
        dim_key, dim_exp = next(iter(dim_map.items()))
        if dim_exp == 1 and dim_key.startswith("[currency_") and dim_key.endswith("]"):
            ccy = dim_key[len("[currency_") : -1]
            converted = core_convert(reduced, ccy)
            return _mag_to_decimal(converted.magnitude), ccy

    # Simplify power * time -> standard energy unit (MW * hours -> MWh, etc.)
    unit_map = dict(units_obj._units)
    for p_unit, t_unit, target in _POWER_TIME_TO_ENERGY:
        if unit_map == {p_unit: 1, t_unit: 1}:
            converted = core_convert(reduced, target)
            return _mag_to_decimal(converted.magnitude), target

    # Simplify single currency units cleanly (e.g. USD, EUR, GBP)
    if len(unit_map) == 1:
        only_name, only_exp = next(iter(unit_map.items()))
        if only_exp == 1 and len(only_name) == 3 and only_name.isupper():
            return _mag_to_decimal(reduced.magnitude), only_name

    # Use compact symbol formatting from Pint
    formatted = f"{units_obj:~}"
    if not formatted or formatted == "dimensionless":
        formatted = "1"
    return _mag_to_decimal(reduced.magnitude), formatted


def convert_dimensional_value(val: DimensionalValue, target_unit: str) -> DimensionalValue:
    """Convert ``val`` to ``target_unit`` using Core Units, raising :class:`DimensionalError` if incompatible."""
    if not isinstance(val, DimensionalValue):
        raise TypeError("val must be a DimensionalValue")
    if val.unit == target_unit:
        return val
    if not are_units_compatible(val.unit, target_unit):
        raise DimensionalError(
            f"Incompatible dimensions: cannot convert {val.unit!r} to {target_unit!r}"
        )
    q = unit_registry.Quantity(val.value, val.unit)
    converted = core_convert(q, target_unit)
    return DimensionalValue(_mag_to_decimal(converted.magnitude), unit=target_unit)


def align_compatible_pair(
    left: DimensionalValue,
    right: DimensionalValue,
) -> tuple[DimensionalValue, DimensionalValue]:
    """Convert ``right`` into ``left.unit`` if dimensionally compatible; otherwise raise :class:`DimensionalError`."""
    if left.unit == right.unit:
        return left, right
    if not are_units_compatible(left.unit, right.unit):
        raise DimensionalError(
            f"Incompatible units {left.unit!r} and {right.unit!r}; explicit normalisation or FX conversion required"
        )
    return left, convert_dimensional_value(right, left.unit)


def multiply_dimensional(left: DimensionalValue, right: DimensionalValue) -> DimensionalValue:
    """Multiply two :class:`DimensionalValue` operands preserving and reducing full physical/currency units."""
    if right.unit == "1":
        return DimensionalValue(left.value * right.value, unit=left.unit)
    if left.unit == "1":
        return DimensionalValue(left.value * right.value, unit=right.unit)
    if left.is_dimensionless and right.is_dimensionless:
        lq = unit_registry.Quantity(left.value, left.unit).to_base_units()
        rq = unit_registry.Quantity(right.value, right.unit).to_base_units()
        return DimensionalValue(_mag_to_decimal(lq.magnitude) * _mag_to_decimal(rq.magnitude), unit="1")

    q_prod = unit_registry.Quantity(left.value, left.unit) * unit_registry.Quantity(right.value, right.unit)
    mag, unit_str = _format_reduced_unit(q_prod)
    return DimensionalValue(mag, unit=unit_str)


def divide_dimensional(left: DimensionalValue, right: DimensionalValue) -> DimensionalValue:
    """Divide ``left`` by ``right`` with full dimensional reduction (``USD/tonne / USD/tonne -> 1``)."""
    if right.value == Decimal("0"):
        raise PrimitiveDivisionByZeroError("Division by zero")
    if right.unit == "1":
        return DimensionalValue(left.value / right.value, unit=left.unit)
    if left.unit == right.unit:
        return DimensionalValue(left.value / right.value, unit="1")
    q_div = unit_registry.Quantity(left.value, left.unit) / unit_registry.Quantity(right.value, right.unit)
    mag, unit_str = _format_reduced_unit(q_div)
    return DimensionalValue(mag, unit=unit_str)


def power_dimensional(base: DimensionalValue, exponent: DimensionalValue) -> DimensionalValue:
    """Raise ``base`` to ``exponent``, enforcing a dimensionless exponent and dimensional consistency."""
    require_dimensionless(exponent, "power exponent")
    exp_val = exponent.value

    if exp_val == Decimal("0"):
        return DimensionalValue(Decimal("1"), unit="1")

    if base.is_dimensionless:
        if base.value < Decimal("0") and exp_val != int(exp_val):
            raise PrimitiveDomainError(
                f"Cannot raise negative base ({base.value}) to non-integer exponent ({exp_val})"
            )
        if base.value == Decimal("0") and exp_val < Decimal("0"):
            raise PrimitiveDomainError("Cannot raise zero to a negative exponent")
        if exp_val == int(exp_val):
            res = base.value ** int(exp_val)
        else:
            # Exact Decimal exp(p * ln(x)) for positive base
            res = (exp_val * base.value.ln()).exp()
        return DimensionalValue(res, unit="1")

    # Dimensional base: require integer or exact-root exponent (e.g. sqrt of squared dimension)
    if exp_val == int(exp_val):
        p_int = int(exp_val)
        if base.value == Decimal("0") and p_int < 0:
            raise PrimitiveDomainError("Cannot raise zero to a negative exponent")
        q_pow = unit_registry.Quantity(base.value, base.unit) ** p_int
        mag, unit_str = _format_reduced_unit(q_pow)
        return DimensionalValue(mag, unit=unit_str)

    # Fractional power on dimensional quantity (e.g. sqrt of (USD/bbl)^2): check if every unit exponent divides cleanly
    if base.value < Decimal("0"):
        raise PrimitiveDomainError(f"Cannot raise negative quantity ({base.value}) to fractional exponent ({exp_val})")
    u = _parse_unit(base.unit)
    new_units = {}
    for uname, uexp in u._units.items():
        prod = Decimal(str(uexp)) * exp_val
        if prod != int(prod):
            raise DimensionalError(
                f"Fractional exponent {exp_val} on dimensional unit {base.unit!r} yields non-integer dimension exponent"
            )
        if int(prod) != 0:
            new_units[uname] = int(prod)
    mag = Decimal("0") if base.value == Decimal("0") else (exp_val * base.value.ln()).exp()
    if not new_units:
        return DimensionalValue(mag, unit="1")
    unit_expr = " * ".join(f"{k}**{v}" if v != 1 else k for k, v in new_units.items())
    q_res = unit_registry.Quantity(mag, unit_expr)
    final_mag, final_unit = _format_reduced_unit(q_res)
    return DimensionalValue(final_mag, unit=final_unit)


def require_dimensionless(val: DimensionalValue, operation_name: str) -> DimensionalValue:
    """Verify ``val`` is dimensionless before transcendental operations (``exp``, ``ln``) (Section 5.3)."""
    if not val.is_dimensionless:
        raise DimensionalError(
            f"{operation_name} requires a dimensionless quantity (got unit {val.unit!r}); "
            "normalise by an explicit reference before applying transcendental functions"
        )
    return val
