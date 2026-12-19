"""Derived FX midpoint reference quotation (Section 13.1)."""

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

__all__ = ("compute_fx_midpoint",)

_TWO = Decimal("2")


def compute_fx_midpoint(quote: FXBidAskQuote, *, allow_crossed: bool = False) -> FXObservation:
    """Compute exact midpoint ``(bid + ask) / 2`` from an :class:`FXBidAskQuote` without silently repairing crossed quotes."""
    if not isinstance(quote, FXBidAskQuote):
        raise TypeError("quote must be an FXBidAskQuote")
    if quote.is_crossed and not allow_crossed:
        raise ValueError(
            f"Cannot compute midpoint on crossed FX quote {quote.pair} (bid={quote.bid} > ask={quote.ask}) "
            "unless allow_crossed=True"
        )
    mid = (quote.bid + quote.ask) / _TWO
    return FXObservation(
        pair=quote.pair,
        rate=mid,
        rate_type=FXRateType.MIDPOINT,
        reference_timestamp=quote.reference_timestamp,
        value_date=quote.value_date,
        tenor=quote.tenor,
        provider=quote.provider,
        fixing_methodology=quote.fixing_methodology,
        revision=quote.revision,
        origin=ObservationOrigin.CALCULATED,
        origin_kind=FXOriginKind.DERIVED_MIDPOINT,
        status=quote.status,
        provenance=FXProvenance(
            origin_kind=FXOriginKind.DERIVED_MIDPOINT,
            provider=quote.provider,
            fixing_methodology=quote.fixing_methodology,
            source_pairs=(quote.pair.symbol,),
            notes=f"bid={quote.bid}, ask={quote.ask}",
        ),
    )
