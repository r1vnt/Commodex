"""Physical substitution, grade, location, and intercommodity conversion exchanges (Section 14.3)."""

from __future__ import annotations

from dataclasses import dataclass

from ..enums import ExerciseTreatment
from .base import ExchangeApplication, ExchangePayoff, ExchangeSettlementMode

__all__ = (
    "CommoditySubstitutionPayoff",
    "GradeExchangePayoff",
    "LocationExchangePayoff",
    "IntercommodityConversionPayoff",
)


@dataclass(frozen=True, kw_only=True)
class CommoditySubstitutionPayoff(ExchangePayoff):
    """Physical commodity substitution right generating explicit delivery and receipt obligations."""

    application: ExchangeApplication = ExchangeApplication.COMMODITY_SUBSTITUTION
    settlement_mode: ExchangeSettlementMode = ExchangeSettlementMode.PHYSICAL_EXCHANGE
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.EXPLICIT


@dataclass(frozen=True, kw_only=True)
class GradeExchangePayoff(ExchangePayoff):
    """Physical grade exchange option (e.g. substituting one crude or metal grade for another)."""

    application: ExchangeApplication = ExchangeApplication.GRADE_EXCHANGE
    settlement_mode: ExchangeSettlementMode = ExchangeSettlementMode.PHYSICAL_EXCHANGE
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.EXPLICIT


@dataclass(frozen=True, kw_only=True)
class LocationExchangePayoff(ExchangePayoff):
    """Physical location exchange / diversion option between two delivery hubs or terminals."""

    application: ExchangeApplication = ExchangeApplication.LOCATION_EXCHANGE
    settlement_mode: ExchangeSettlementMode = ExchangeSettlementMode.PHYSICAL_EXCHANGE
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.EXPLICIT


@dataclass(frozen=True, kw_only=True)
class IntercommodityConversionPayoff(ExchangePayoff):
    """Intercommodity conversion right exchanging an input feedstock for an output product."""

    application: ExchangeApplication = ExchangeApplication.INTERCOMMODITY_CONVERSION
    settlement_mode: ExchangeSettlementMode = ExchangeSettlementMode.PHYSICAL_EXCHANGE
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC
