"""Two-leg cross-rate derivation through a shared pivot currency (Section 13.1 & 13.3)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from ..enums import ObservationOrigin
from .currency_pair import CurrencyPair, parse_currency_pair
from .types import (
    FXObservation,
    FXOriginKind,
    FXProvenance,
    FXRateType,
)

__all__ = ("derive_cross_rate",)

_ONE = Decimal("1")


def _orient_leg(obs: FXObservation, from_ccy: str, to_ccy: str) -> Decimal | None:
    if obs.base_currency == from_ccy and obs.quote_currency == to_ccy:
        return obs.rate
    if obs.base_currency == to_ccy and obs.quote_currency == from_ccy:
        return _ONE / obs.rate
    return None


def derive_cross_rate(
    leg1: FXObservation,
    leg2: FXObservation,
    *,
    target_pair: CurrencyPair | str,
    max_timing_mismatch: timedelta | None = None,
    require_same_tenor: bool = True,
    require_same_value_date: bool = True,
) -> FXObservation:
    """Derive ``target_pair`` from two compatible :class:`FXObservation` legs sharing a pivot currency."""
    if not isinstance(leg1, FXObservation) or not isinstance(leg2, FXObservation):
        raise TypeError("leg1 and leg2 must be FXObservation instances")
    if not leg1.is_live_market_observation or not leg2.is_live_market_observation:
        raise ValueError("Cannot derive a market cross rate from fixed contractual FX terms")

    target = parse_currency_pair(target_pair)

    if require_same_tenor and leg1.tenor.upper() != leg2.tenor.upper():
        raise ValueError(f"Cross-rate legs have incompatible tenors ({leg1.tenor!r} vs {leg2.tenor!r})")
    if require_same_value_date and leg1.value_date != leg2.value_date:
        raise ValueError(
            f"Cross-rate legs have incompatible value dates ({leg1.value_date} vs {leg2.value_date})"
        )

    mismatch = abs(leg1.reference_timestamp - leg2.reference_timestamp)
    if max_timing_mismatch is not None:
        if not isinstance(max_timing_mismatch, timedelta) or max_timing_mismatch < timedelta(0):
            raise ValueError("max_timing_mismatch must be a non-negative timedelta")
        if mismatch > max_timing_mismatch:
            raise ValueError(
                f"Cross-rate leg timing mismatch ({mismatch}) exceeds max_timing_mismatch ({max_timing_mismatch})"
            )

    c1 = {leg1.base_currency, leg1.quote_currency}
    c2 = {leg2.base_currency, leg2.quote_currency}
    shared = c1 & c2
    if len(shared) != 1:
        raise ValueError(
            f"Pairs {leg1.pair} and {leg2.pair} must share exactly one pivot currency (found {sorted(shared)})"
        )
    pivot = next(iter(shared))

    # Try leg1: base -> pivot, leg2: pivot -> quote; or vice versa
    r1 = _orient_leg(leg1, target.base, pivot)
    r2 = _orient_leg(leg2, pivot, target.quote)
    if r1 is None or r2 is None:
        r1 = _orient_leg(leg2, target.base, pivot)
        r2 = _orient_leg(leg1, pivot, target.quote)
    if r1 is None or r2 is None:
        raise ValueError(
            f"Cannot form target pair {target} from legs {leg1.pair} and {leg2.pair} via pivot {pivot}"
        )

    cross_rate = r1 * r2
    provider = leg1.provider if leg1.provider == leg2.provider else f"{leg1.provider}+{leg2.provider}"
    methodology = (
        leg1.fixing_methodology
        if leg1.fixing_methodology == leg2.fixing_methodology
        else None
    )

    return FXObservation(
        pair=target,
        rate=cross_rate,
        rate_type=FXRateType.CROSS,
        reference_timestamp=max(leg1.reference_timestamp, leg2.reference_timestamp),
        value_date=leg1.value_date if leg1.value_date == leg2.value_date else None,
        tenor=leg1.tenor,
        provider=provider,
        fixing_methodology=methodology,
        revision=max(leg1.revision, leg2.revision),
        origin=ObservationOrigin.CALCULATED,
        origin_kind=FXOriginKind.DERIVED_CROSS,
        status=leg1.status,
        provenance=FXProvenance(
            origin_kind=FXOriginKind.DERIVED_CROSS,
            provider=provider,
            fixing_methodology=methodology,
            source_pairs=(leg1.pair.symbol, leg2.pair.symbol),
            pivot_currency=pivot,
            timing_mismatch=mismatch,
        ),
    )
