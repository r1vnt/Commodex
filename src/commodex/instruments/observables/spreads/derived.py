"""Derived spread calculation engine integrating Core spread conventions and Core Units (Section 11)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta
from decimal import Decimal
from typing import Any

from ....core.conventions.quotation.enums import SpreadQuotationMode, SpreadType
from ....core.conventions.quotation.spreads import SpreadQuotationConvention
from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    SpreadAdjustment,
    SpreadCategory,
    SpreadLegObservation,
    SpreadObservation,
    SpreadOriginKind,
    SpreadProvenance,
    TimingSynchronisationPolicy,
)

__all__ = (
    "compute_leg_timing_mismatch",
    "check_leg_synchronisation",
    "normalise_leg_price",
    "derive_simple_spread",
    "derive_spread_from_convention",
)

_SPREAD_TYPE_TO_CATEGORY: dict[SpreadType, SpreadCategory] = {
    SpreadType.CALENDAR_SPREAD: SpreadCategory.CALENDAR,
    SpreadType.LOCATION_SPREAD: SpreadCategory.LOCATION,
    SpreadType.QUALITY_SPREAD: SpreadCategory.QUALITY,
    SpreadType.BASIS_SPREAD: SpreadCategory.BASIS,
    SpreadType.CRACK_SPREAD: SpreadCategory.CRACK,
    SpreadType.SPARK_SPREAD: SpreadCategory.SPARK,
    SpreadType.DARK_SPREAD: SpreadCategory.DARK,
    SpreadType.CLEAN_SPARK_SPREAD: SpreadCategory.CLEAN_SPARK,
    SpreadType.CLEAN_DARK_SPREAD: SpreadCategory.CLEAN_DARK,
    SpreadType.CRUSH_SPREAD: SpreadCategory.CRUSH,
    SpreadType.RATIO_SPREAD: SpreadCategory.RATIO,
}


def _positive_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite() or dec <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return dec


def compute_leg_timing_mismatch(legs: Sequence[SpreadLegObservation]) -> timedelta | None:
    """Return elapsed spread ``max(ts) - min(ts)`` across legs with timestamps, or ``None`` if <2 timestamps."""
    timestamps = [leg.effective_timestamp for leg in legs if leg.effective_timestamp is not None]
    if len(timestamps) < 2:
        return None
    return max(timestamps) - min(timestamps)


def check_leg_synchronisation(
    legs: Sequence[SpreadLegObservation],
    policy: TimingSynchronisationPolicy | None = None,
) -> timedelta | None:
    """Validate leg reference dates and timing mismatch against ``policy``; return observed mismatch."""
    pol = policy if policy is not None else TimingSynchronisationPolicy()
    if len(legs) < 2:
        raise ValueError("Spread derivation requires at least two leg observations")

    if pol.require_same_reference_date:
        dates = {leg.reference_date for leg in legs}
        if len(dates) > 1:
            raise ValueError(f"Spread legs have mismatched reference dates: {sorted(dates)}")

    missing_ts = [leg.leg_id for leg in legs if leg.effective_timestamp is None]
    if pol.require_timestamps and missing_ts:
        raise ValueError(f"Spread legs missing required timestamps: {missing_ts}")

    mismatch = compute_leg_timing_mismatch(legs)
    if pol.max_timing_mismatch is not None:
        if mismatch is None:
            if missing_ts:
                raise ValueError(
                    f"Cannot verify max_timing_mismatch ({pol.max_timing_mismatch}) because legs lack timestamps: {missing_ts}"
                )
        elif mismatch > pol.max_timing_mismatch:
            raise ValueError(
                f"Spread leg timing mismatch ({mismatch}) exceeds maximum permissible ({pol.max_timing_mismatch})"
            )
    return mismatch


def _unit_price_conversion_factor(src_unit: str, dst_unit: str) -> Decimal | None:
    """Derive exact price-per-unit conversion factor (price/src_unit -> price/dst_unit) via Core Units.

    Because price is quoted *per* unit, converting ``P (currency / src_unit)`` to
    ``currency / dst_unit`` multiplies ``P`` by ``(1 dst_unit expressed in src_unit)``.
    For example: 1 bbl = 42 gal => ``USD/gal * 42 = USD/bbl``.
    """
    if src_unit.strip().lower() == dst_unit.strip().lower():
        return Decimal("1")
    try:
        qty = convert_units(Quantity(Decimal("1"), dst_unit), src_unit)
        return Decimal(str(qty.magnitude))
    except Exception:
        return None


def normalise_leg_price(
    leg: SpreadLegObservation,
    *,
    target_currency: str,
    target_unit: str,
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    explicit_unit_factor: Decimal | None = None,
) -> tuple[Decimal, dict[str, Decimal], dict[str, Decimal]]:
    """Normalise a leg's price into ``(target_currency, target_unit)`` using explicit FX and Core Units."""
    price = leg.price
    fx_used: dict[str, Decimal] = {}
    unit_used: dict[str, Decimal] = {}

    if leg.currency != target_currency:
        rate: Decimal | None = None
        if fx_rates is not None:
            if (leg.currency, target_currency) in fx_rates:
                rate = _positive_decimal(fx_rates[(leg.currency, target_currency)], "fx_rate")
            elif (target_currency, leg.currency) in fx_rates:
                inv = _positive_decimal(fx_rates[(target_currency, leg.currency)], "fx_rate")
                rate = Decimal("1") / inv
        if rate is None:
            raise ValueError(
                f"Leg {leg.leg_id!r} currency {leg.currency!r} differs from target {target_currency!r}; "
                "supply an explicit FX rate in fx_rates"
            )
        price = price * rate
        fx_used[f"{leg.currency}->{target_currency}"] = rate

    if explicit_unit_factor is not None:
        factor = _positive_decimal(explicit_unit_factor, f"unit_factor[{leg.leg_id}]")
        price = price * factor
        unit_used[f"{leg.leg_id}:{leg.quotation_unit}->{target_unit}"] = factor
    elif leg.quotation_unit.strip().lower() != target_unit.strip().lower():
        factor = _unit_price_conversion_factor(leg.quotation_unit, target_unit)
        if factor is None:
            raise ValueError(
                f"Leg {leg.leg_id!r} unit {leg.quotation_unit!r} cannot be automatically converted to "
                f"{target_unit!r}; supply an explicit unit conversion/heat-rate factor"
            )
        price = price * factor
        unit_used[f"{leg.leg_id}:{leg.quotation_unit}->{target_unit}"] = factor

    return price, fx_used, unit_used


def _sum_adjustments(
    adjustments: Sequence[SpreadAdjustment],
    *,
    target_currency: str,
    target_unit: str,
) -> Decimal:
    total = Decimal("0")
    for adj in adjustments:
        if not isinstance(adj, SpreadAdjustment):
            raise TypeError("adjustments must contain SpreadAdjustment instances")
        if adj.currency != target_currency:
            raise ValueError(
                f"Adjustment {adj.adjustment_type!r} currency ({adj.currency}) != target ({target_currency})"
            )
        if adj.unit.lower() != target_unit.lower():
            raise ValueError(
                f"Adjustment {adj.adjustment_type!r} unit ({adj.unit}) != target ({target_unit})"
            )
        total += adj.amount
    return total


def derive_simple_spread(
    leg1: SpreadLegObservation,
    leg2: SpreadLegObservation,
    *,
    spread_id: str,
    category: SpreadCategory | str = SpreadCategory.INTERCOMMODITY,
    target_currency: str | None = None,
    target_unit: str | None = None,
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    unit_factors: Mapping[str, Decimal] | None = None,
    adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    convention_id: str | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a two-leg difference spread ``S = r1 * P1 - r2 * P2 + adjustments`` with full normalisation."""
    if not isinstance(leg1, SpreadLegObservation) or not isinstance(leg2, SpreadLegObservation):
        raise TypeError("leg1 and leg2 must be SpreadLegObservation instances")

    mismatch = check_leg_synchronisation((leg1, leg2), sync_policy)
    ccy = target_currency or leg1.currency
    unit = target_unit or leg1.quotation_unit
    uf_map = unit_factors or {}

    p1, fx1, u1 = normalise_leg_price(
        leg1, target_currency=ccy, target_unit=unit, fx_rates=fx_rates, explicit_unit_factor=uf_map.get(leg1.leg_id)
    )
    p2, fx2, u2 = normalise_leg_price(
        leg2, target_currency=ccy, target_unit=unit, fx_rates=fx_rates, explicit_unit_factor=uf_map.get(leg2.leg_id)
    )
    adj_total = _sum_adjustments(adjustments, target_currency=ccy, target_unit=unit)

    spread_value = (leg1.ratio * p1) - (leg2.ratio * p2) + adj_total
    ts = max((t for t in (leg1.effective_timestamp, leg2.effective_timestamp) if t is not None), default=None)

    return SpreadObservation(
        spread_id=spread_id,
        category=category,
        value=spread_value,
        currency=ccy,
        quotation_unit=unit,
        reference_date=max(leg1.reference_date, leg2.reference_date),
        quotation_mode=SpreadQuotationMode.DIFFERENCE,
        origin=ObservationOrigin.CALCULATED,
        origin_kind=SpreadOriginKind.DERIVED_FROM_LEGS,
        status=status,
        observed_at=ts,
        legs=(leg1, leg2),
        adjustments=tuple(adjustments),
        provenance=SpreadProvenance(
            origin_kind=SpreadOriginKind.DERIVED_FROM_LEGS,
            convention_id=convention_id,
            leg_observable_ids=(leg1.observable_id, leg2.observable_id),
            timing_mismatch=mismatch,
            fx_rates_applied={**fx1, **fx2},
            unit_factors_applied={**u1, **u2},
        ),
        metadata=metadata if metadata is not None else {},
    )


def derive_spread_from_convention(
    convention: SpreadQuotationConvention,
    leg_observations: Mapping[str, SpreadLegObservation],
    *,
    spread_id: str,
    target_currency: str,
    target_unit: str | None = None,
    category: SpreadCategory | str | None = None,
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    unit_factors: Mapping[str, Decimal] | None = None,
    output_divisor: Decimal | int | str = Decimal("1"),
    adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a multi-leg spread governed by a Core :class:`SpreadQuotationConvention`.

    Applies Core convention leg signs, contractual leg ratios, default unit relationship
    factors (unless overridden in ``unit_factors``), FX conversion, optional ``output_divisor``
    (e.g. ``Decimal('3')`` for a per-barrel 3:2:1 crack), timing-mismatch checks, and adjustments.
    """
    if not isinstance(convention, SpreadQuotationConvention):
        raise TypeError("convention must be a SpreadQuotationConvention")

    ordered_legs: list[SpreadLegObservation] = []
    for leg_conv in convention.legs:
        if leg_conv.leg_id not in leg_observations:
            raise ValueError(
                f"Missing leg observation for convention leg_id {leg_conv.leg_id!r} "
                f"(convention={convention.convention_id})"
            )
        obs = leg_observations[leg_conv.leg_id]
        if not isinstance(obs, SpreadLegObservation):
            raise TypeError(f"leg_observations[{leg_conv.leg_id!r}] must be a SpreadLegObservation")
        ordered_legs.append(obs)

    mismatch = check_leg_synchronisation(ordered_legs, sync_policy)

    # Infer physical unit portion from convention.output_quotation_unit (e.g. "USD/bbl" -> "bbl")
    if target_unit is None:
        raw_out = convention.output_quotation_unit
        target_unit = raw_out.split("/", 1)[1].strip() if "/" in raw_out else raw_out

    # Collect default unit relationship factors from Core convention
    conv_default_factors: dict[str, Decimal] = {}
    for rel in convention.unit_relationships:
        if rel.default_factor is not None:
            conv_default_factors.setdefault(rel.from_leg_id, rel.default_factor)

    uf_override = unit_factors or {}
    div = _positive_decimal(output_divisor, "output_divisor")

    fx_all: dict[str, Decimal] = {}
    unit_all: dict[str, Decimal] = {}
    normalised_by_leg: dict[str, Decimal] = {}

    for leg_conv, obs in zip(convention.legs, ordered_legs, strict=True):
        explicit_factor = uf_override.get(leg_conv.leg_id)
        if explicit_factor is None and obs.quotation_unit.strip().lower() != target_unit.strip().lower():
            explicit_factor = conv_default_factors.get(leg_conv.leg_id)
        norm_price, fx_u, unit_u = normalise_leg_price(
            obs,
            target_currency=target_currency,
            target_unit=target_unit,
            fx_rates=fx_rates,
            explicit_unit_factor=explicit_factor,
        )
        normalised_by_leg[leg_conv.leg_id] = norm_price
        fx_all.update(fx_u)
        unit_all.update(unit_u)

    adj_total = _sum_adjustments(adjustments, target_currency=target_currency, target_unit=target_unit)

    if convention.quotation_mode is SpreadQuotationMode.RATIO:
        num = sum((leg_conv.ratio * normalised_by_leg[leg_conv.leg_id] for leg_conv in convention.long_legs), Decimal("0"))
        den = sum((leg_conv.ratio * normalised_by_leg[leg_conv.leg_id] for leg_conv in convention.short_legs), Decimal("0"))
        if den == Decimal("0"):
            raise ValueError("Short-leg denominator is zero in RATIO spread convention")
        spread_value = (num / den) / div + adj_total
    else:
        raw_sum = sum(
            (Decimal(leg_conv.sign) * leg_conv.ratio * normalised_by_leg[leg_conv.leg_id] for leg_conv in convention.legs),
            Decimal("0"),
        )
        spread_value = (raw_sum / div) + adj_total

    resolved_cat = (
        SpreadCategory(str(category).strip().lower())
        if category is not None
        else _SPREAD_TYPE_TO_CATEGORY.get(convention.spread_type, SpreadCategory.CUSTOM)
    )
    ts = max((leg.effective_timestamp for leg in ordered_legs if leg.effective_timestamp is not None), default=None)

    return SpreadObservation(
        spread_id=spread_id,
        category=resolved_cat,
        value=spread_value,
        currency=target_currency,
        quotation_unit=target_unit,
        reference_date=max(leg.reference_date for leg in ordered_legs),
        quotation_mode=convention.quotation_mode,
        origin=ObservationOrigin.CALCULATED,
        origin_kind=SpreadOriginKind.DERIVED_FROM_LEGS,
        status=status,
        observed_at=ts,
        legs=tuple(ordered_legs),
        adjustments=tuple(adjustments),
        provenance=SpreadProvenance(
            origin_kind=SpreadOriginKind.DERIVED_FROM_LEGS,
            convention_id=str(convention.convention_id),
            leg_observable_ids=tuple(leg.observable_id for leg in ordered_legs),
            timing_mismatch=mismatch,
            fx_rates_applied=fx_all,
            unit_factors_applied=unit_all,
            output_divisor=div,
        ),
        metadata=metadata if metadata is not None else {},
    )
