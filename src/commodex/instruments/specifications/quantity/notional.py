"""Linear reference notionals only. No discounting, option valuation or margin."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from ..identifiers import _text
from ..quotation import normalise_price
from .contract_multiplier import _linear, resolve_contract_multiplier
from .enums import LotSizeModel
from .validation import number


def _convert(amount, currency, target_currency, fx_rates):
    if target_currency is None or target_currency == currency:
        return amount
    from ....core.units.conversions import triangulate_fx_rate

    if not currency or not fx_rates:
        raise ValueError("Conversion requires a source currency and FX rates")
    return amount * triangulate_fx_rate(fx_rates, currency, target_currency)


def calculate_notional(
    specification, price=None, *, reference_price=None, contracts=1, gross=False,
    currency=None, target_currency=None, fx_rates=None, price_scale=None, **context,
) -> Decimal:
    """Prices are per economic output unit unless quantity_unit is supplied.

    Basket prices are keyed by component ID and share one currency. Gross
    notional sums absolute component notionals before any offsetting.
    """
    if (price is None) == (reference_price is None):
        raise ValueError("Supply either price or reference_price")
    price = reference_price if price is None else price
    contracts = number(contracts, "contracts")
    if specification.lot_size.model == LotSizeModel.INDEX_MULTIPLIER:
        denomination = specification.lot_size.output_unit
        if currency is not None and currency != denomination:
            raise ValueError("Index point multiplier and notional currency conflict")
        currency = denomination
    multiplier = resolve_contract_multiplier(specification, **context)
    if price_scale is not None and price_scale.major_currency is not None:
        if currency is not None and currency != price_scale.major_currency:
            raise ValueError("Price scale and notional currency conflict")
        currency = price_scale.major_currency

    def amount(size, level):
        level = number(level, "price")
        if price_scale is not None:
            level = normalise_price(level, price_scale)
        value = _linear(size, contracts, level)
        return abs(value) if gross else value

    if isinstance(multiplier, Mapping):
        if not isinstance(price, Mapping) or price.keys() != multiplier.keys():
            raise ValueError("Supply exactly one price per basket component")
        total = sum(amount(size, price[key]) for key, size in multiplier.items())
    else:
        total = amount(multiplier, price)
    return _convert(total, currency, target_currency, fx_rates)


@dataclass(frozen=True, slots=True)
class NotionalLeg:
    """A separately calculated signed reference amount, outside reusable terms."""

    leg_id: str
    amount: Decimal
    currency: str

    def __post_init__(self):
        from ....core.units.currencies import parse_currency

        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "amount", number(self.amount, "amount"))
        object.__setattr__(self, "currency", parse_currency(self.currency).code)


def leg_notionals(legs, *, target_currency, fx_rates=None):
    amounts = {}
    for leg in legs:
        if not isinstance(leg, NotionalLeg):
            raise TypeError("Expected NotionalLeg")
        if leg.leg_id in amounts:
            raise ValueError("Duplicate leg ID")
        amounts[leg.leg_id] = _convert(leg.amount, leg.currency, target_currency, fx_rates)
    if not amounts:
        raise ValueError("Expected at least one leg")
    return MappingProxyType(amounts)


def aggregate_notional(legs, *, target_currency, fx_rates=None, gross=False):
    amounts = leg_notionals(legs, target_currency=target_currency, fx_rates=fx_rates)
    return sum(abs(amount) if gross else amount for amount in amounts.values())
