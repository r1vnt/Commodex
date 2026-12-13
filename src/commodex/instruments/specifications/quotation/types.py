"""Immutable quotation terms embedded in a product specification."""

from dataclasses import dataclass

from .price_bounds import PriceBoundsSpecification
from .price_scale import PriceScale
from .price_units import PriceUnit
from .quotation_basis import QuotationBasisSpecification
from .quotation_format import QuotationFormat
from .tick_size import validate_tick_grid
from .tick_tables import TickGrid, TickTable
from .validation import validate_quotation


@dataclass(frozen=True, slots=True)
class QuotationSpecification:
    tick_size: TickGrid
    basis: QuotationBasisSpecification = QuotationBasisSpecification()
    scale: PriceScale | None = None
    display: QuotationFormat | None = None
    bounds: PriceBoundsSpecification | None = None

    def __post_init__(self):
        validate_tick_grid(self.tick_size)
        if not isinstance(self.basis, QuotationBasisSpecification):
            raise TypeError("Expected a quotation basis specification")
        for value, kind in ((self.scale, PriceScale), (self.display, QuotationFormat),
                            (self.bounds, PriceBoundsSpecification)):
            if value is not None and not isinstance(value, kind):
                raise TypeError(f"Expected {kind.__name__}")
        if self.scale is not None and self.scale.major_currency not in (None, self.price_unit.currency):
            raise ValueError("Price scale currency conflicts with quotation")

    @property
    def price_unit(self) -> PriceUnit:
        grid = self.tick_size
        rule = grid.bands[0].tick if isinstance(grid, TickTable) else grid
        return PriceUnit(rule.quotation_unit, rule.currency)

    def validate(self, price, **options):
        validate_quotation(self, price, **options)
