"""Order restrictions in contracts or lots, independent of delivered amounts."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.quantity import MinimumQuantityRule, validate_trade_quantity
from ..identifiers import _text
from .enums import TradeSizeBasis
from .validation import positive


@dataclass(frozen=True, slots=True)
class TradeSizeSpecification:
    minimum: Decimal = Decimal(1)
    maximum: Decimal | None = None
    increment: Decimal | None = Decimal(1)
    whole_lots: bool = True
    basis: TradeSizeBasis = TradeSizeBasis.CONTRACTS
    minimum_block: Decimal | None = None
    minimum_spread: Decimal | None = None
    market_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "basis", TradeSizeBasis(self.basis))
        if type(self.whole_lots) is not bool:
            raise TypeError("whole_lots must be boolean")
        if self.market_id is not None:
            object.__setattr__(self, "market_id", _text(self.market_id, "market_id"))
        for name in ("minimum", "maximum", "increment", "minimum_block", "minimum_spread"):
            value = getattr(self, name)
            if value is not None or name == "minimum":
                object.__setattr__(self, name, positive(value, name))
        if self.maximum is not None and any(
            n is not None and n > self.maximum for n in (self.minimum, self.minimum_block, self.minimum_spread)
        ):
            raise ValueError("Minimum exceeds maximum order size")

    def validate(self, size, *, lots_per_contract=1, block=False, spread=False, market_id=None):
        if self.market_id is not None and self.market_id != market_id:
            raise ValueError("Trade restriction requires matching market_id")
        rule = MinimumQuantityRule(self.minimum, self.basis.value, self.increment, self.maximum)
        validate_trade_quantity(size, rule)
        lots = Decimal(size)
        if self.basis == TradeSizeBasis.CONTRACTS:
            lots *= positive(lots_per_contract, "lots_per_contract")
        if self.whole_lots and lots != lots.to_integral_value():
            raise ValueError("Whole lots required")
        if block and self.minimum_block is not None and size < self.minimum_block:
            raise ValueError("Below minimum block size")
        if spread and self.minimum_spread is not None and size < self.minimum_spread:
            raise ValueError("Below minimum spread size")


def validate_trade_size(size, specification: TradeSizeSpecification, **context):
    specification.validate(size, **context)
