"""Exact FX rate inversion and directional bid/ask inversion (Section 13.3)."""

from __future__ import annotations

from decimal import Decimal

from ..enums import ObservationOrigin
from .types import (
    FXBidAskQuote,
    FXObservation,
    FXOriginKind,
    FXProvenance,
    FXRateType,
)

__all__ = (
    "invert_fx_observation",
    "invert_fx_bid_ask",
)

_ONE = Decimal("1")


def invert_fx_observation(observation: FXObservation) -> FXObservation:
    """Invert ``base/quote`` rate ``r`` into ``quote/base`` rate ``1 / r`` with explicit provenance."""
    if not isinstance(observation, FXObservation):
        raise TypeError("observation must be an FXObservation")
    inv_pair = observation.pair.inverted()
    inv_rate = _ONE / observation.rate
    return FXObservation(
        pair=inv_pair,
        rate=inv_rate,
        rate_type=FXRateType.INVERSE,
        reference_timestamp=observation.reference_timestamp,
        value_date=observation.value_date,
        tenor=observation.tenor,
        provider=observation.provider,
        fixing_methodology=observation.fixing_methodology,
        revision=observation.revision,
        origin=ObservationOrigin.CALCULATED,
        origin_kind=FXOriginKind.DERIVED_INVERSE,
        status=observation.status,
        published_at=observation.published_at,
        valid_until=observation.valid_until,
        provenance=FXProvenance(
            origin_kind=FXOriginKind.DERIVED_INVERSE,
            provider=observation.provider,
            fixing_methodology=observation.fixing_methodology,
            source_pairs=(observation.pair.symbol,),
            notes=f"Inverted from {observation.pair.symbol}={observation.rate}",
        ),
    )


def invert_fx_bid_ask(quote: FXBidAskQuote) -> FXBidAskQuote:
    """Correctly invert a directional two-sided FX quote: ``inv_bid = 1 / ask``, ``inv_ask = 1 / bid``."""
    if not isinstance(quote, FXBidAskQuote):
        raise TypeError("quote must be an FXBidAskQuote")
    return FXBidAskQuote(
        pair=quote.pair.inverted(),
        bid=_ONE / quote.ask,
        ask=_ONE / quote.bid,
        reference_timestamp=quote.reference_timestamp,
        provider=quote.provider,
        value_date=quote.value_date,
        tenor=quote.tenor,
        fixing_methodology=quote.fixing_methodology,
        revision=quote.revision,
        origin_kind=FXOriginKind.DERIVED_INVERSE,
        status=quote.status,
        metadata={
            **dict(quote.metadata),
            "inverted_from_pair": quote.pair.symbol,
            "source_bid": str(quote.bid),
            "source_ask": str(quote.ask),
        },
    )
