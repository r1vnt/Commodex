"""Cocoa forwards: crop and delivery periods, quality and origin differentials."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.pricing import PriceAdjustment, quality_adjustment
from ..commodity import is_mass
from ..exceptions import ForwardValidationError
from .common import AgriculturalForward

__all__ = ["CocoaCrop", "CocoaForward"]


class CocoaCrop(StrEnum):
    MAIN = "main"
    MID = "mid"


@dataclass(frozen=True, slots=True, kw_only=True)
class CocoaForward(AgriculturalForward):
    """``origin_differentials`` are signed per-unit amounts by origin; ``maximum_bean_count`` is beans per 100 g."""

    crop: CocoaCrop
    grade: str
    origin_differentials: Mapping[str, Decimal] = field(default_factory=dict)
    maximum_bean_count: int | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "crop", CocoaCrop(self.crop))
        object.__setattr__(self, "grade", _text(self.grade, "grade"))
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        if self.crop_year is None:
            raise ForwardValidationError("Cocoa is contracted by crop year")
        differentials = {_text(k, "origin"): _exact_decimal(v, "origin differential")
                         for k, v in dict(self.origin_differentials).items()}
        if self.origins and set(differentials) - self.origins:
            raise ForwardValidationError("Differentials must name eligible origins")
        object.__setattr__(self, "origin_differentials", MappingProxyType(differentials))
        if self.maximum_bean_count is not None and (
                type(self.maximum_bean_count) is not int or self.maximum_bean_count <= 0):
            raise ForwardValidationError("The bean count is a positive whole number")

    def origin_adjustment(self, origin: str) -> PriceAdjustment | None:
        self.check_origin(origin)
        amount = self.origin_differentials.get(origin)
        return None if amount is None else quality_adjustment(amount, f"origin differential {origin}")

    def bean_count_breach(self, bean_count: int) -> str | None:
        if self.maximum_bean_count is None or bean_count <= self.maximum_bean_count:
            return None
        return f"bean count {bean_count} exceeds {self.maximum_bean_count}"
