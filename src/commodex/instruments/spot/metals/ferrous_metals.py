"""Mill products with explicit dimensions, metallurgy and eligible product grades."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.units import Q_
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError
from .common import MetalSpot, positive


class FerrousProduct(StrEnum):
    STEEL = "steel"
    REBAR = "rebar"
    BILLET = "billet"
    COIL = "coil"


@dataclass(frozen=True, slots=True, kw_only=True)
class FerrousMetalSpot(MetalSpot):
    product: FerrousProduct
    metallurgy_reference: str
    dimensions: tuple[tuple[str, Decimal, str], ...] = ()

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        object.__setattr__(self, "product", FerrousProduct(self.product))
        _text(self.metallurgy_reference, "metallurgy specification")
        dims = tuple((_text(name, "dimension"), positive(amount, name), _text(unit, "unit"))
                     for name, amount, unit in self.dimensions)
        if len({name for name, _, _ in dims}) != len(dims) or any(
            not Q_(amount, unit).is_compatible_with("m") for _, amount, unit in dims
        ):
            raise SpotValidationError("Expected unique named length dimensions")
        object.__setattr__(self, "dimensions", dims)
