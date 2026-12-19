"""Derived midpoint price calculations from two-sided bid/offer quotations."""

from __future__ import annotations

from ..enums import ObservationOrigin
from .enums import PriceSourceKind, PriceType
from .types import BidOfferObservation, PriceObservation

__all__ = ("derive_midpoint_price",)


def derive_midpoint_price(bid_offer: BidOfferObservation) -> PriceObservation:
    """Derive an exact Decimal midpoint :class:`PriceObservation` from a :class:`BidOfferObservation`."""
    if not isinstance(bid_offer, BidOfferObservation):
        raise TypeError("bid_offer must be a BidOfferObservation")
    return PriceObservation(
        observable_reference=bid_offer.observable_reference,
        amount=bid_offer.midpoint,
        currency=bid_offer.currency,
        quotation_unit=bid_offer.quotation_unit,
        price_type=PriceType.MIDPOINT,
        observation_date=bid_offer.observation_date,
        instant=bid_offer.instant,
        published_at=bid_offer.published_at,
        status=bid_offer.status,
        source_kind=PriceSourceKind.DERIVED,
        origin=ObservationOrigin.CALCULATED,
        price_scale=bid_offer.price_scale,
        quotation_scale_factor=bid_offer.quotation_scale_factor,
        location_id=bid_offer.location_id,
        grade_id=bid_offer.grade_id,
        metadata={"bid": str(bid_offer.bid), "ask": str(bid_offer.ask), "spread": str(bid_offer.spread)},
    )
