"""A fixed instrument or a rule over a futures product's eligible inventory."""

from dataclasses import dataclass
from datetime import date

from ....core.calendar.rolling.types import ContractSelectionSpec
from .._common import SpecificationReference
from ..identifiers import InstrumentId, ProductId
from .enums import ReferenceSelection, UnderlyingType


@dataclass(frozen=True, slots=True)
class FuturesUnderlying:
    product_id: ProductId
    selection: ReferenceSelection
    instrument_id: InstrumentId | None = None
    month_offset: int | None = None
    prompt_date: date | None = None
    roll_selector: ContractSelectionSpec | None = None
    specification: SpecificationReference | None = None

    def __post_init__(self):
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        mode = ReferenceSelection(self.selection)
        object.__setattr__(self, "selection", mode)
        if mode in (ReferenceSelection.BENCHMARK_OBSERVATION, ReferenceSelection.BASKET,
                    ReferenceSelection.EXTERNAL):
            raise ValueError("Expected a futures selection rule")
        for field, required in (
            ("instrument_id", ReferenceSelection.FIXED_CONTRACT),
            ("month_offset", ReferenceSelection.RELATIVE_MONTH),
            ("prompt_date", ReferenceSelection.FIXED_PROMPT_DATE),
        ):
            if (getattr(self, field) is not None) != (mode == required):
                raise ValueError(f"{field} belongs exclusively to {required.value}")
        if self.instrument_id is not None:
            object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        if self.month_offset is not None and (type(self.month_offset) is not int or self.month_offset < 0):
            raise ValueError("Expected a non-negative offset from the front contract")
        if self.prompt_date is not None and type(self.prompt_date) is not date:
            raise TypeError("Expected a prompt date")
        if mode == ReferenceSelection.ROLLING:
            selector = self.roll_selector if self.roll_selector is not None else ContractSelectionSpec()
            if not isinstance(selector, ContractSelectionSpec) or selector.target_count != 1:
                raise ValueError("Expected a single-target Calendar selector")
            object.__setattr__(self, "roll_selector", selector)
        elif self.roll_selector is not None:
            raise ValueError("Roll selector requires rolling selection")
        if self.specification is not None and not isinstance(self.specification, SpecificationReference):
            raise TypeError("Expected a specification reference")

    @property
    def underlying_type(self):
        return UnderlyingType.FUTURE if self.instrument_id else UnderlyingType.FUTURES_PRODUCT
