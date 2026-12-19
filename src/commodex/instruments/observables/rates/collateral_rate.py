"""Collateral remuneration rate observations integrating Core collateral conventions (Section 12.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.collateral.enums import RemunerationCompounding
from ....core.conventions.collateral.remuneration import CashCollateralRemunerationRule
from ....core.conventions.day_count import DayCountConvention
from ..enums import ObservationOrigin
from .types import (
    CompoundingConvention,
    RateCategory,
    RateObservation,
    RatePublicationBasis,
    RateQuotingUnit,
)

__all__ = (
    "create_collateral_rate",
    "apply_collateral_remuneration_rule",
)

_REMUN_COMP_MAP: dict[RemunerationCompounding, CompoundingConvention] = {
    RemunerationCompounding.SIMPLE: CompoundingConvention.SIMPLE,
    RemunerationCompounding.DAILY_COMPOUNDED: CompoundingConvention.DAILY_COMPOUNDED,
    RemunerationCompounding.MONTHLY_COMPOUNDED: CompoundingConvention.MONTHLY,
}


def create_collateral_rate(
    rate_id: str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    tenor: str = "ON",
    day_count_convention: DayCountConvention | str = "ACT/360",
    compounding: CompoundingConvention | str = CompoundingConvention.SIMPLE,
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.BILATERAL_AGREED,
    quoting_unit: RateQuotingUnit | str = RateQuotingUnit.DECIMAL,
    **kwargs: Any,
) -> RateObservation:
    """Create a collateral remuneration :class:`RateObservation`."""
    kwargs.pop("category", None)
    return RateObservation(
        rate_id=rate_id,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        currency=currency,
        tenor=tenor,
        day_count_convention=day_count_convention,
        compounding=compounding,
        publication_basis=publication_basis,
        category=RateCategory.COLLATERAL,
        quoting_unit=quoting_unit,
        **kwargs,
    )


def apply_collateral_remuneration_rule(
    benchmark_observation: RateObservation,
    rule: CashCollateralRemunerationRule,
    *,
    rate_id: str | None = None,
) -> RateObservation:
    """Apply a Core :class:`CashCollateralRemunerationRule` (spread_bps, negative floor, day-count) to a rate."""
    if not isinstance(benchmark_observation, RateObservation):
        raise TypeError("benchmark_observation must be a RateObservation")
    if not isinstance(rule, CashCollateralRemunerationRule):
        raise TypeError("rule must be a CashCollateralRemunerationRule")
    if benchmark_observation.currency != rule.currency:
        raise ValueError(
            f"Benchmark rate currency ({benchmark_observation.currency}) != "
            f"remuneration rule currency ({rule.currency})"
        )

    eff_rate = rule.effective_rate(benchmark_observation.as_decimal_rate)
    comp = _REMUN_COMP_MAP.get(rule.compounding, CompoundingConvention.CUSTOM)
    return RateObservation(
        rate_id=rate_id or f"COLLATERAL.{rule.currency}.{rule.reference_rate_id}",
        reference_date=benchmark_observation.reference_date,
        value=eff_rate,
        currency=rule.currency,
        tenor=benchmark_observation.tenor,
        day_count_convention=rule.day_count_id,
        compounding=comp,
        publication_basis=RatePublicationBasis.BILATERAL_AGREED,
        category=RateCategory.COLLATERAL,
        quoting_unit=RateQuotingUnit.DECIMAL,
        origin=ObservationOrigin.CALCULATED,
        status=benchmark_observation.status,
        published_at=benchmark_observation.published_at,
        metadata={
            "benchmark_rate_id": benchmark_observation.rate_id,
            "benchmark_decimal_rate": str(benchmark_observation.as_decimal_rate),
            "spread_bps": str(rule.spread_bps),
            "negative_rate_policy": rule.negative_rate_policy.value,
        },
    )
