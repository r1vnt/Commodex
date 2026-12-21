"""Lossless spelling and unit normalisation for immutable spot definitions."""

from dataclasses import replace

from ..base.identifiers import normalise_instrument_id
from ..base.normalisation import normalise_price, normalise_quantity, normalise_references, normalise_terms
from .base import SpotInstrument
from .exceptions import InvalidSpotContractError


def normalise_spot(instrument: SpotInstrument) -> SpotInstrument:
    """Preserve external identity, contractual observation bindings, dates and versions.

    Formula and provisional quotation scales belong to their expressions. Only
    ordinary fixed prices can be rescaled independently of those dependencies.
    """
    if not isinstance(instrument, SpotInstrument):
        raise InvalidSpotContractError("Expected a spot instrument definition")
    terms = normalise_terms(instrument.get_terms())
    pricing = instrument.pricing_terms
    if pricing.fixed_price is not None and not pricing.parameters and not pricing.provisional_pricing:
        pricing = normalise_price(pricing)
    return replace(instrument, instrument_id=normalise_instrument_id(instrument.instrument_id),
                   quantity_terms=terms.quantity, pricing_terms=pricing,
                   settlement_terms=terms.settlement, delivery_terms=terms.delivery,
                   payment_terms=terms.payment)


__all__ = ["normalise_spot", "normalise_quantity", "normalise_price", "normalise_references", "normalise_terms"]
