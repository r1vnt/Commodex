"""Contract economics: the single source of contract size, quotation unit, currency scale and multiplier.

    Contract value = P × s × Q_c

``P`` is the quoted price, ``s`` (``price_scale``) converts the quoted
currency unit into the settlement currency, and ``Q_c`` is the contract size
expressed in the quotation's quantity unit. For 5,000 bushels quoted in US
cents per bushel, a 0.25 cent tick is worth 0.25 × 0.01 × 5,000 = 12.50 USD.

The physical size (5,000 bu) and the monetary multiplier (50 USD per cent) are
separate fields, and everything downstream reads them from here. The cash
flow engine applies one multiplier to both money and delivered quantity, so
:meth:`ContractEconomics.engine_inputs` converts the price into major
currency per *physical* unit first; passing a cents price with a 5,000 bushel
multiplier would pay 100 times too much.

When the quotation's quantity unit differs from the size unit, the factor
comes from the core units library if both share a dimension (barrels and US
gallons, tonnes and pounds). A conversion that needs a density or heat
content (barrels to tonnes, cubic metres of gas to MMBtu) is refused unless
the contract states the factor.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal

from ....core.units import Q_
from ..enums import ContractSizeClass
from ..exceptions import (
    FuturesValidationError,
    InvalidFuturesPriceError,
    InvalidTickError,
)
from ..types import exact_decimal

__all__ = ["ContractEconomics", "EngineInputs", "unit_conversion_factor"]

_SIGNIFICANT = 15  # the units library stores factors as binary floats: take the digits it really holds


def unit_conversion_factor(from_unit: str, to_unit: str) -> Decimal | None:
    """``to_unit`` per ``from_unit`` from the core units library, or None if they share no dimension.

    Unknown units also give None, so the caller must state the factor.
    """
    if from_unit == to_unit:
        return Decimal(1)
    try:
        source, target = Q_(1, from_unit), Q_(1, to_unit)
        if source.dimensionality != target.dimensionality:
            return None
        magnitude = source.to(to_unit).magnitude
    except Exception:  # an unknown unit name: the factor must be stated  # noqa: BLE001
        return None
    return Decimal(format(magnitude, f".{_SIGNIFICANT}g")).normalize()


def _text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FuturesValidationError(f"{name} is required")
    return value.strip()


@dataclass(frozen=True, slots=True, kw_only=True)
class EngineInputs:
    """A price and multiplier the cash flow engine can use for both money and quantity.

    ``price`` is major settlement currency per physical ``size_unit``;
    ``multiplier`` is the physical size of one contract. ``price ×
    multiplier`` is the contract value, and ``multiplier × contracts`` the
    delivered quantity.
    """

    price: Decimal
    multiplier: Decimal
    contracts: int
    currency: str
    size_unit: str

    @property
    def quantity(self) -> Decimal:
        return self.multiplier * self.contracts

    @property
    def amount(self) -> Decimal:
        return self.price * self.multiplier * self.contracts


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractEconomics:
    """What one contract is and what it is worth per unit of quoted price.

    * ``contract_size`` / ``size_unit``: the physical size (5,000 bu).
    * ``currency``: the settlement currency, in major units (USD).
    * ``quotation_unit``: the quote as written (``USc/bu``), with
      ``quote_currency`` (``USc``) and ``quote_quantity_unit`` (``bu``,
      default the size unit) when they differ from the settlement terms.
    * ``price_scale`` (``s``): settlement currency per quoted currency unit
      (0.01 from cents).
    * ``unit_factor``: quote quantity units per size unit. Derived from the
      units library when the units share a dimension (a supplied value must
      agree); it must be stated, with ``unit_factor_source``, when they do
      not.
    * ``multiplier``: settlement currency per contract per one quoted unit
      (``s × Q_c``). Derived and stored; a supplied value is checked.
    * ``tick_value``: ``tick_size × multiplier``; a supplied value is checked.
    """

    contract_size: Decimal
    size_unit: str
    currency: str
    quotation_unit: str
    tick_size: Decimal
    price_scale: Decimal = Decimal(1)
    quote_currency: str | None = None
    quote_quantity_unit: str | None = None
    unit_factor: Decimal | None = None
    unit_factor_source: str | None = None
    size_class: ContractSizeClass = ContractSizeClass.STANDARD
    multiplier: Decimal | None = None
    tick_value: Decimal | None = None

    def __post_init__(self):
        set_ = object.__setattr__
        set_(self, "contract_size", exact_decimal(self.contract_size, "contract_size", positive=True, allow_zero=False))
        set_(self, "tick_size", exact_decimal(self.tick_size, "tick_size", positive=True, allow_zero=False))
        set_(self, "price_scale", exact_decimal(self.price_scale, "price_scale", positive=True, allow_zero=False))
        for name in ("size_unit", "currency", "quotation_unit"):
            set_(self, name, _text(getattr(self, name), name))
        set_(self, "currency", self.currency.upper())
        set_(self, "size_class", ContractSizeClass(self.size_class))
        if self.quote_currency is not None:
            set_(self, "quote_currency", _text(self.quote_currency, "quote_currency"))
            if self.quote_currency.upper() == self.currency and self.price_scale != 1:
                raise FuturesValidationError(
                    f"A price quoted in {self.currency} needs no currency scale (price_scale is {self.price_scale})")
        quote_unit = _text(self.quote_quantity_unit, "quote_quantity_unit") \
            if self.quote_quantity_unit is not None else self.size_unit
        set_(self, "quote_quantity_unit", quote_unit)
        set_(self, "unit_factor", self._resolve_factor(quote_unit))
        derived = self.price_scale * self.contract_size * self.unit_factor
        if self.multiplier is None:
            set_(self, "multiplier", derived)
        elif exact_decimal(self.multiplier, "multiplier") != derived:
            raise FuturesValidationError(
                f"multiplier {self.multiplier} does not equal price_scale × contract_size × unit factor ({derived})")
        tick = self.tick_size * self.multiplier
        if self.tick_value is None:
            set_(self, "tick_value", tick)
        elif exact_decimal(self.tick_value, "tick_value") != tick:
            raise FuturesValidationError(f"tick_value {self.tick_value} does not equal tick_size × multiplier ({tick})")

    def _resolve_factor(self, quote_unit: str) -> Decimal:
        derivable = unit_conversion_factor(self.size_unit, quote_unit)
        if self.unit_factor is None:
            if derivable is None:
                raise FuturesValidationError(
                    f"Converting {self.size_unit} into {quote_unit} needs a density, heat content or other "
                    "contractual factor: state unit_factor and its source")
            if self.unit_factor_source is not None:
                raise FuturesValidationError("unit_factor_source describes a stated unit_factor")
            return derivable
        stated = exact_decimal(self.unit_factor, "unit_factor", positive=True, allow_zero=False)
        if derivable is not None:
            if stated != derivable:
                raise FuturesValidationError(
                    f"{self.size_unit} to {quote_unit} is a fixed conversion ({derivable}), not {stated}")
            return derivable
        if self.unit_factor_source is None:
            raise FuturesValidationError("A stated unit_factor names its contractual source")
        _text(self.unit_factor_source, "unit_factor_source")
        return stated

    # -- derived quantities ---------------------------------------------------------------------

    @property
    def point_value(self) -> Decimal:
        """Settlement currency per contract for a move of one quoted unit (the multiplier)."""
        return self.multiplier

    @property
    def quoted_size(self) -> Decimal:
        """``Q_c``: the contract size in the quotation's quantity unit."""
        return self.contract_size * self.unit_factor

    def value_of_move(self, price_change, contracts: int = 1) -> Decimal:
        """Money for ``price_change`` (in quoted units) on ``contracts`` contracts (signed)."""
        _contracts(contracts)
        return exact_decimal(price_change, "price_change") * self.multiplier * contracts

    def notional(self, price, contracts: int = 1) -> Decimal:
        """Contract value ``P × s × Q_c`` at ``price``, in ``currency`` (signed by ``contracts``)."""
        _contracts(contracts)
        return exact_decimal(price, "price") * self.multiplier * contracts

    def quantity(self, contracts: int) -> Decimal:
        """Physical quantity of ``contracts`` contracts in ``size_unit``."""
        _contracts(contracts)
        return self.contract_size * contracts

    def settlement_price(self, price) -> Decimal:
        """``price`` as major settlement currency per physical ``size_unit``."""
        return exact_decimal(price, "price") * self.price_scale * self.unit_factor

    def quoted_price(self, settlement_price) -> Decimal:
        """The inverse of :meth:`settlement_price`."""
        return exact_decimal(settlement_price, "settlement_price") / (self.price_scale * self.unit_factor)

    def engine_inputs(self, price, contracts: int) -> EngineInputs:
        """Inputs for the cash flow engine, converted to major currency per physical unit first."""
        _contracts(contracts)
        inputs = EngineInputs(price=self.settlement_price(price), multiplier=self.contract_size,
                              contracts=contracts, currency=self.currency, size_unit=self.size_unit)
        if inputs.amount != self.notional(price, contracts):
            raise InvalidFuturesPriceError("Converted price and multiplier do not reproduce the contract value")
        return inputs

    def is_on_tick(self, price) -> bool:
        return exact_decimal(price, "price") % self.tick_size == 0

    def check_on_tick(self, price) -> Decimal:
        value = exact_decimal(price, "price")
        if value % self.tick_size:
            raise InvalidTickError(f"{value} is not a multiple of the tick size {self.tick_size}")
        return value

    def with_contract_size(self, contract_size) -> ContractEconomics:
        """These economics with another physical size (a power or gas maturity's own delivered quantity).

        The multiplier and tick value are derived again from the new size.
        """
        return replace(self, contract_size=contract_size, multiplier=None, tick_value=None)


def _contracts(contracts) -> None:
    if type(contracts) is not int:
        raise FuturesValidationError("Contracts are a whole number")
