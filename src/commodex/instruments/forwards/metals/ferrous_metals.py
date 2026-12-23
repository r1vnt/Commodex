"""Ferrous metal forwards: steel products and other iron and steel forms.

A forward names the product form, the metallurgical standard or grade it
must meet, its nominal dimensions with tolerances, and chemistry or
mechanical limits checked against the mill certificate.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.units import Q_
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import QualityCheck, QualityLimit, check_quality, positive
from ..exceptions import ForwardValidationError
from .common import MetalDeliveryTerms, MetalForward

__all__ = ["Dimension", "FerrousForward", "FerrousProduct"]


class FerrousProduct(StrEnum):
    STEEL = "steel"
    REBAR = "rebar"
    BILLET = "billet"
    SLAB = "slab"
    HOT_ROLLED_COIL = "hot_rolled_coil"
    COLD_ROLLED_COIL = "cold_rolled_coil"
    PLATE = "plate"
    WIRE_ROD = "wire_rod"
    PIG_IRON = "pig_iron"
    DIRECT_REDUCED_IRON = "direct_reduced_iron"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class Dimension:
    """A nominal length dimension with a symmetric tolerance in the same unit."""

    name: str
    nominal: Decimal
    unit: str
    tolerance: Decimal = Decimal(0)

    def __post_init__(self):
        object.__setattr__(self, "name", _text(self.name, "dimension"))
        object.__setattr__(self, "nominal", positive(self.nominal, self.name))
        object.__setattr__(self, "tolerance", _exact_decimal(self.tolerance, "tolerance"))
        if self.tolerance < 0 or not Q_(1, self.unit).is_compatible_with("m"):
            raise ForwardValidationError("A dimension is a length with a non-negative tolerance")

    def breach(self, measured) -> str | None:
        value = _exact_decimal(measured, self.name)
        if abs(value - self.nominal) > self.tolerance:
            return f"{self.name} {value} {self.unit} is outside {self.nominal} +/- {self.tolerance}"
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class FerrousForward(MetalForward):
    product: FerrousProduct
    metallurgy_reference: str
    dimensions: tuple[Dimension, ...] = ()
    limits: tuple[QualityLimit, ...] = ()
    mill_certificate_required: bool = True
    delivery: MetalDeliveryTerms | None = None

    def __post_init__(self):
        MetalForward.__post_init__(self)
        object.__setattr__(self, "product", FerrousProduct(self.product))
        object.__setattr__(self, "metallurgy_reference", _text(self.metallurgy_reference, "metallurgy standard"))
        object.__setattr__(self, "dimensions", tuple(self.dimensions))
        object.__setattr__(self, "limits", tuple(self.limits))
        if any(not isinstance(d, Dimension) for d in self.dimensions):
            raise ForwardValidationError("Expected dimensions")
        if len({d.name for d in self.dimensions}) != len(self.dimensions):
            raise ForwardValidationError("Dimension names must be unique")
        if any(not isinstance(limit, QualityLimit) for limit in self.limits):
            raise ForwardValidationError("Expected quality limits")
        if self.delivery is not None and not isinstance(self.delivery, MetalDeliveryTerms):
            raise ForwardValidationError("Expected metal delivery terms")

    def check(self, *, dimensions: Mapping[str, object], certificate: Mapping[str, object] | None) -> QualityCheck:
        """Measured dimensions and certified properties against the contract; a missing certificate is a breach."""
        check = check_quality(self.limits, certificate or {})
        breaches = dict(check.breaches)
        missing = list(check.missing)
        for dimension in self.dimensions:
            if dimension.name not in dimensions:
                missing.append(dimension.name)
            elif problem := dimension.breach(dimensions[dimension.name]):
                breaches[dimension.name] = problem
        if self.mill_certificate_required and certificate is None:
            breaches["mill_certificate"] = "no mill certificate supplied"
        return QualityCheck(breaches, tuple(missing))
