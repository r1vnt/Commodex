"""Commodex validation implementation and public interfaces."""
from __future__ import annotations

from array import array
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
import copy
from dataclasses import fields, is_dataclass
from decimal import Decimal, localcontext
from functools import wraps
import inspect
import math
import numbers
from typing import TYPE_CHECKING, Any
import pint


_IMMUTABLE_MAGNITUDE_TYPES = (int, float, Decimal, str, bytes)

_FORWARD_YIELD_PREFIXES = (
    "raw_to_",
    "wet_to_dry",
    "wmt_to_dmt",
    "wmt_to_odt",
    "wmt_to_contained",
    "wmt_to_payable",
    "dmt_to_contained",
    "dmt_to_payable",
    "seed_mass_to_",
    "seed_cotton_to_",
    "whole_to_",
    "live_to_",
    "gross_to_",
    "milk_to_solids",
    "shell_to_",
    "paddy_to_",
    "brown_to_milled",
    "greasy_to_",
    "clean_to_top",
    "crude_to_refined",
    "solution_to_active",
    "alloy_to_contained",
    "feedstock_mass_to_",
    "glazed_to_net",
    "honey_to_beeswax",
    "mass_to_bdmt",
    "uf6_mass_to_kgu",
    "uo2_mass_to_kgu",
    "u3o8_to_natural_kgu",
)

_FORWARD_YIELD_SUFFIXES = (
    "_yield_mass",
    "_recovered_mass",
    "_payable_mass",
    "_contained_mass",
)

_FORWARD_YIELD_NAMES = frozenset({
    "fine_mass",
    "calcined_mass",
    "clinker_from_cement",
    "treo_mass",
    "ndpr_element_mass",
    "metallic_iron_mass",
    "oxide_bound_iron_mass",
    "contained_hydrogen_mass",
})


def mass_conserving(function):
    """Mark a processing or extraction method as subject to feedstock mass conservation."""
    function._mass_conservation = True
    return function


def mass_unchecked(function):
    """Opt an inverse or stoichiometric expansion method out of automatic mass-reduction checks."""
    function._mass_conservation = False
    return function


def _is_forward_mass_yield_method(name: str, member: Any) -> bool:
    flag = getattr(member, "_mass_conservation", None)
    if flag is not None:
        return bool(flag)
    return (
        name in _FORWARD_YIELD_NAMES
        or name.startswith(_FORWARD_YIELD_PREFIXES)
        or name.endswith(_FORWARD_YIELD_SUFFIXES)
    )


def _safety_copy_quantities(value):
    if isinstance(value, pint.Quantity):
        mag = value.magnitude
        copied_mag = mag if isinstance(mag, _IMMUTABLE_MAGNITUDE_TYPES) else copy.deepcopy(mag)
        return value._REGISTRY.Quantity(copied_mag, value.units)
    if isinstance(value, tuple):
        return tuple(_safety_copy_quantities(item) for item in value)
    return value


class _safety_QuantitySnapshot:
    """Defensive quantity views for frozen physical-reference records."""
    __slots__ = ()

    def __getattribute__(self, name):
        return _safety_copy_quantities(object.__getattribute__(self, name))


_safety_SEMANTIC_SCOPE = ContextVar("unit_semantic_scope", default=False)


@contextmanager
def semantic_conversion():
    token = _safety_SEMANTIC_SCOPE.set(True)
    try:
        yield
    finally:
        _safety_SEMANTIC_SCOPE.reset(token)


def authorized_conversion(function):
    @wraps(function)
    def call(*args, **kwargs):
        with semantic_conversion():
            return function(*args, **kwargs)
    return call


def _safety_finite_tree(value, label):
    if hasattr(value, "_REGISTRY"):
        from commodex.core.units.registry import validate_registry_quantity
        validate_registry_quantity(value)
        if hasattr(value, "magnitude"):
            _safety_finite_tree(value.magnitude, label)
        return
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"{label} must be finite.")
        return
    if isinstance(value, (float, numbers.Real)) and not isinstance(value, (bool, int)):
        if not math.isfinite(float(value)):
            raise ValueError(f"{label} must be finite.")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            _safety_finite_tree(item, f"{label}.{key}")
    elif isinstance(value, (tuple, list, set, frozenset)):
        for item in value:
            _safety_finite_tree(item, label)
    elif isinstance(value, (array, memoryview)) or callable(getattr(value, "tolist", None)):
        _safety_finite_tree(value.tolist(), label)


def _has_negative_magnitude(magnitude: Any) -> bool:
    if isinstance(magnitude, (int, float, Decimal)) and not isinstance(magnitude, bool):
        return magnitude < 0
    if isinstance(magnitude, (tuple, list)):
        return any(_has_negative_magnitude(item) for item in magnitude)
    if isinstance(magnitude, (array, memoryview)) or callable(getattr(magnitude, "tolist", None)):
        return _has_negative_magnitude(magnitude.tolist())
    return False


def _max_scalar_comparison_exceeded(output_val: Any, source_val: Any) -> bool:
    scalar_types = (numbers.Real, Decimal)
    output_scalar = isinstance(output_val, scalar_types)
    source_scalar = isinstance(source_val, scalar_types)
    if output_scalar and source_scalar:
        # Decimal comparison avoids overflow to infinity hiding a mass imbalance.
        out = output_val if isinstance(output_val, Decimal) else Decimal(str(output_val))
        source = source_val if isinstance(source_val, Decimal) else Decimal(str(source_val))
        with localcontext() as context:
            context.prec = max(34, len(out.as_tuple().digits), len(source.as_tuple().digits)) + 4
            return out < 0 or out > source + max(Decimal('1e-10'), abs(source) * Decimal('1e-12'))
    if output_scalar != source_scalar:
        raise ValueError('Output and feedstock mass shapes must match.')
    out_list = output_val.tolist() if callable(getattr(output_val, "tolist", None)) else list(output_val)
    src_list = source_val.tolist() if callable(getattr(source_val, "tolist", None)) else list(source_val)
    if len(out_list) != len(src_list):
        raise ValueError('Output and feedstock mass shapes must match.')
    return any(_max_scalar_comparison_exceeded(o, s) for o, s in zip(out_list, src_list))


def validated_assay(cls):
    """Reject nonfinite fields and keep explicit assay methods authorized."""
    initialize = cls.__init__

    @wraps(initialize)
    def checked_init(self, *args, **kwargs):
        for item in args:
            _safety_finite_tree(item, cls.__name__)
        _safety_finite_tree(kwargs, cls.__name__)
        initialize(self, *args, **kwargs)
        if is_dataclass(self):
            for field in fields(self):
                value = getattr(self, field.name)
                _safety_finite_tree(value, field.name)
                if value is not None and isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
                    if field.name.endswith(("_pct", "_percentage")) and "_per_" not in field.name and not 0 <= value <= 100:
                        raise ValueError(f"{field.name} must be in [0, 100].")
        # Independent co-products cannot exceed their common feedstock mass.
        for names in (
            ("oil_yield_pct", "meal_yield_pct"),
            ("oil_yield_pct", "fishmeal_yield_pct"),
            ("processing_yield_pct", "secondary_yield_pct"),
            ("lint_turnout_pct", "cottonseed_turnout_pct"),
            ("fat_pct", "protein_pct"),
        ):
            values = [getattr(self, name, None) for name in names]
            if all(value is not None for value in values) and sum(values) > 100 + 1e-10:
                raise ValueError(f"Combined mass yields {names} cannot exceed 100%.")
        for child, parent in (("edible_yield_pct", "dressed_yield_pct"), ("boneless_meat_pct_of_live", "rtc_dressing_pct")):
            child_value, parent_value = getattr(self, child, None), getattr(self, parent, None)
            if child_value is not None and parent_value is not None and child_value > parent_value:
                raise ValueError(f"{child} cannot exceed {parent} on the same feedstock basis.")

    cls.__init__ = checked_init
    for name, member in tuple(vars(cls).items()):
        if name.startswith("_"):
            continue
        if isinstance(member, staticmethod):
            setattr(cls, name, staticmethod(_safety_checked_static(member.__func__, name)))
        elif callable(member) and not isinstance(member, (classmethod, property)):
            setattr(cls, name, _safety_checked_method(member, name))
    return cls


def _safety_checked_static(function, name):
    @wraps(function)
    def checked(*args, **kwargs):
        _safety_finite_tree(args, name)
        _safety_finite_tree(kwargs, name)
        with semantic_conversion():
            result = function(*args, **kwargs)
            _safety_finite_tree(result, name)
            return result
    return checked


def _ordered_call_values(signature: inspect.Signature, self_obj: Any, args: tuple[Any, ...], kwargs: dict[str, Any]) -> tuple[Any, ...]:
    try:
        bound = signature.bind_partial(self_obj, *args, **kwargs)
    except TypeError:
        return (*args, *kwargs.values())
    ordered: list[Any] = []
    params = signature.parameters
    for param_name, val in list(bound.arguments.items())[1:]:
        kind = params[param_name].kind
        if kind == inspect.Parameter.VAR_POSITIONAL:
            ordered.extend(val)
        elif kind == inspect.Parameter.VAR_KEYWORD:
            ordered.extend(val.values())
        else:
            ordered.append(val)
    return tuple(ordered)


def _safety_checked_method(member, name):
    enforce_mass_balance = _is_forward_mass_yield_method(name, member)
    signature = inspect.signature(member)
    expected_basis = next(
        (
            basis
            for prefix, basis in (
                ("wmt_to_", "wet"),
                ("dmt_to_", "dry"),
                ("contained_metal_to_", "contained"),
                ("payable_metal_to_", "payable"),
            )
            if name.startswith(prefix)
        ),
        None,
    )

    def is_mass(quantity):
        return (
            len(quantity.dimensionality) == 1
            and next(iter(quantity.dimensionality.values())) == 1
            and next(iter(quantity.dimensionality))
            in {"[mass]", "[wet_bulk_mass]", "[dry_bulk_mass]", "[contained_metal_mass]", "[payable_metal_mass]"}
        )

    @wraps(member)
    def checked(self, *args, **kwargs):
        _safety_finite_tree(args, name)
        _safety_finite_tree(kwargs, name)
        ordered_values = _ordered_call_values(signature, self, args, kwargs)
        quantities = [
            value
            for value in ordered_values
            if hasattr(value, "magnitude") and hasattr(value, "dimensionality")
        ]
        for idx, quantity in enumerate(quantities):
            if idx == 0 and expected_basis is not None:
                tags = set(quantity._REGISTRY._semantic_tags(quantity.units._units))
                if tags and tags != {expected_basis}:
                    raise ValueError(f"{name} requires {expected_basis}-basis input, not {tags}.")
            if is_mass(quantity) and _has_negative_magnitude(quantity.magnitude):
                raise ValueError(f"{name} requires non-negative physical mass.")
        with semantic_conversion():
            result = member(self, *args, **kwargs)
            _safety_finite_tree(result, name)
            if enforce_mass_balance and quantities and hasattr(result, "magnitude") and is_mass(result) and is_mass(quantities[0]):
                registry = result._REGISTRY
                value = registry._convert_mass_scale(result.magnitude, result.units._units, registry.kg._units)
                source = registry._convert_mass_scale(quantities[0].magnitude, quantities[0].units._units, registry.kg._units)
                if _max_scalar_comparison_exceeded(value, source):
                    raise ValueError(f"{name} violates feedstock mass balance.")
            return result

    return checked

__all__ = ('authorized_conversion', 'mass_conserving', 'mass_unchecked', 'semantic_conversion', 'validated_assay')
