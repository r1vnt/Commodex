"""Lossless normalisation of forward definitions (section 28).

Normalising standardises spelling only: identifier case and whitespace,
currency codes, unit aliases and quotations, using the shared Base spelling
(``tonne`` becomes ``mt``, ``usd/tonne`` becomes ``USD / mt``). It never rescales a quantity,
changes a price, moves a date or rebinds an observation, and normalising an
already normalised forward returns an equal forward.

Stored forms use that canonical spelling so every instrument agrees.
:func:`display_unit` and :func:`display_quotation` give the market's usual
short form for people (``USD/t``, ``EUR/MWh``, ``USD/bbl``); they are for
reports only and are never written back into a definition.

Prices that belong to a formula or a provisional quotation keep their own
scale; only an ordinary fixed price is passed through the shared price
normaliser.
"""

from __future__ import annotations

from dataclasses import replace

from ...core.units import Q_
from ...core.units.currencies import resolve_currency
from ..base.identifiers import normalise_instrument_id
from ..base.normalisation import (
    _unit,
    normalise_price,
    normalise_quantity,
    normalise_references,
    normalise_terms,
)
from .base import ForwardInstrument
from .exceptions import InvalidForwardContractError, InvalidForwardPriceError

__all__ = [
    "display_quotation",
    "display_unit",
    "normalise_contract",
    "normalise_forward",
    "normalise_price",
    "normalise_quantity",
    "normalise_quotation_unit",
    "normalise_references",
    "normalise_structure",
    "normalise_terms",
    "normalise_unit",
]


def normalise_unit(unit: str) -> str:
    """The canonical spelling of a physical unit, refusing any lossy rewrite."""
    return _unit(unit)


def normalise_quotation_unit(quotation: str, currency: str | None = None) -> str:
    """``"usd/tonne"`` → ``"USD / mt"``, the shared Base spelling. The currency must match ``currency`` if given."""
    if not isinstance(quotation, str) or "/" not in quotation:
        raise InvalidForwardPriceError(f"Expected a quotation such as 'USD/bbl', not {quotation!r}")
    code, per = (part.strip() for part in quotation.split("/", 1))
    code = resolve_currency(code.upper()).code
    if currency is not None and code != resolve_currency(currency.upper()).code:
        raise InvalidForwardPriceError(f"Quotation {quotation} is not in {currency}")
    return _unit(f"{code}/{per}")


# Usual trading symbols, keyed by the unit registry's canonical name.
_SYMBOLS = {
    "mt": "t", "metric_ton": "t", "kilogram": "kg", "gram": "g", "pound": "lb", "toz": "ozt", "ounce": "oz",
    "commodity_short_ton": "st", "commodity_long_ton": "lt", "bbl": "bbl", "oil_barrel": "bbl", "gallon_petroleum": "gal",
    "liter": "L", "meter ** 3": "m3", "m3": "m3", "megawatt_hour": "MWh", "kilowatt_hour": "kWh",
    "gigawatt_hour": "GWh", "megawatt": "MW", "gigajoule": "GJ", "megajoule": "MJ", "MMBtu_it": "MMBtu",
    "btu_it": "Btu", "therm_it": "therm",
}


def display_unit(unit: str) -> str:
    """The usual short symbol for a unit (``tonne`` → ``t``), for display only."""
    canonical = str(Q_(1, unit).units)
    return _SYMBOLS.get(canonical, f"{Q_(1, unit).units:~}".replace(" ", ""))


def display_quotation(quotation: str) -> str:
    """``"USD / mt"`` → ``"USD/t"``, for display only. Stored quotations keep the canonical form."""
    if not isinstance(quotation, str) or "/" not in quotation:
        raise InvalidForwardPriceError(f"Expected a quotation such as 'USD/bbl', not {quotation!r}")
    code, per = (part.strip() for part in quotation.split("/", 1))
    return f"{resolve_currency(code.upper()).code}/{display_unit(per)}"


def normalise_forward(instrument: ForwardInstrument) -> ForwardInstrument:
    """Standardise identifiers, currencies, units and quotation spelling of one forward definition."""
    if not isinstance(instrument, ForwardInstrument):
        raise InvalidForwardContractError("Expected a forward instrument definition")
    terms = normalise_terms(instrument.get_terms())
    pricing = instrument.pricing_terms
    if pricing.currency:
        pricing = replace(pricing, currency=resolve_currency(pricing.currency.upper()).code)
    if pricing.quotation_unit and "/" in pricing.quotation_unit:
        pricing = replace(pricing, quotation_unit=normalise_quotation_unit(pricing.quotation_unit, pricing.currency))
    if pricing.fixed_price is not None and not pricing.parameters and not pricing.provisional_pricing:
        pricing = normalise_price(pricing)
    quantity = terms.quantity if terms.quantity is not None else instrument.quantity_terms
    settlement = terms.settlement if terms.settlement is not None else instrument.settlement_terms
    if settlement.settlement_currency:
        settlement = replace(settlement, settlement_currency=resolve_currency(
            settlement.settlement_currency.upper()).code)
    return replace(
        instrument, instrument_id=normalise_instrument_id(instrument.instrument_id), quantity_terms=quantity,
        pricing_terms=pricing, settlement_terms=settlement,
        delivery_terms=terms.delivery if terms.delivery is not None else instrument.delivery_terms,
        legs=tuple(normalise_leg(leg) for leg in instrument.legs),
    )


def normalise_leg(leg):
    """Legs keep their identity and order; only nested definitions are normalised."""
    inner = getattr(leg, "instrument", None)
    return replace(leg, instrument=normalise_forward(inner)) if isinstance(inner, ForwardInstrument) else leg


def normalise_contract(contract):
    """A contract with its definition (and any settlement reference's quotation) normalised."""
    reference = contract.settlement_reference
    if reference is not None and reference.quotation_unit and "/" in reference.quotation_unit:
        reference = replace(reference, quotation_unit=normalise_quotation_unit(reference.quotation_unit))
    return replace(contract, instrument=normalise_forward(contract.instrument), settlement_reference=reference)


def normalise_structure(structure):
    """Every leg's contract normalised; leg identities, parties and order are unchanged."""
    legs = tuple(replace(leg, contract=normalise_contract(leg.contract)) for leg in structure.legs)
    common = _unit(structure.common_unit) if structure.common_unit else None
    return replace(structure, legs=legs, common_unit=common)
