"""Enumerations for contractual commodity benchmark conventions."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "BenchmarkAssessmentType",
    "BenchmarkAveragingMethod",
    "CessationAction",
    "CessationTrigger",
    "CorrectionTreatment",
    "FallbackAction",
    "MethodologyType",
    "ObservationStatus",
    "PublicationTimingType",
    "SubstitutionAdjustmentType",
    "SubstitutionBasis",
]


class BenchmarkAssessmentType(StrEnum):
    """Commercial nature of a published benchmark price assessment."""

    OUTRIGHT = "outright"
    DIFFERENTIAL = "differential"
    SPREAD = "spread"
    INDEX = "index"
    BASKET = "basket"
    FORMULA = "formula"
    AUCTION = "auction"
    EXCHANGE_SETTLEMENT = "exchange_settlement"
    CUSTOM = "custom"


class MethodologyType(StrEnum):
    """Underlying price-discovery methodology used by the benchmark administrator."""

    MARKET_ON_CLOSE = "market_on_close"
    TRANSACTION_WEIGHTED = "transaction_weighted"
    VWAP = "vwap"
    TWAP = "twap"
    SURVEY_PANEL = "survey_panel"
    EXCHANGE_SETTLEMENT = "exchange_settlement"
    AUCTION_CLEARING = "auction_clearing"
    NETBACK = "netback"
    FORMULA_DERIVED = "formula_derived"
    CUSTOM = "custom"


class BenchmarkAveragingMethod(StrEnum):
    """Contractual method for combining scheduled benchmark observations."""

    SINGLE_OBSERVATION = "single_observation"
    ARITHMETIC_MEAN = "arithmetic_mean"
    WEIGHTED_MEAN = "weighted_mean"
    VOLUME_WEIGHTED = "volume_weighted"
    TIME_WEIGHTED = "time_weighted"
    MEDIAN = "median"
    TRIMMED_MEAN = "trimmed_mean"
    CUSTOM = "custom"


class PublicationTimingType(StrEnum):
    """Relationship between assessment date and benchmark publication date."""

    SAME_DAY = "same_day"
    NEXT_BUSINESS_DAY = "next_business_day"
    LAG_BUSINESS_DAYS = "lag_business_days"
    LAG_CALENDAR_DAYS = "lag_calendar_days"
    WEEKLY_SCHEDULE = "weekly_schedule"
    MONTHLY_SCHEDULE = "monthly_schedule"
    CUSTOM = "custom"


class ObservationStatus(StrEnum):
    """Lifecycle status of an individual benchmark observation."""

    PRELIMINARY = "preliminary"
    FINAL = "final"
    CORRECTED = "corrected"
    RESTATED = "restated"
    DISRUPTED = "disrupted"
    MISSING = "missing"
    FALLBACK = "fallback"
    SUBSTITUTED = "substituted"


class CorrectionTreatment(StrEnum):
    """Contractual rule governing benchmark revisions and restatements."""

    IGNORE_REVISIONS = "ignore_revisions"
    APPLY_WITHIN_WINDOW = "apply_within_window"
    ALWAYS_APPLY_FINAL = "always_apply_final"
    TRUE_UP_ADJUSTMENT = "true_up_adjustment"
    REQUIRE_BILATERAL_AGREEMENT = "require_bilateral_agreement"
    CUSTOM = "custom"


class FallbackAction(StrEnum):
    """Contractual fallback mechanism for missing or disrupted observations."""

    PRIOR_OBSERVATION = "prior_observation"
    NEXT_OBSERVATION = "next_observation"
    INTERPOLATE = "interpolate"
    SECONDARY_BENCHMARK = "secondary_benchmark"
    DEALER_POLL = "dealer_poll"
    DEFER_OBSERVATION = "defer_observation"
    AVERAGE_AVAILABLE = "average_available"
    PROVISIONAL_THEN_TRUE_UP = "provisional_then_true_up"
    ERROR = "error"
    CUSTOM = "custom"


class CessationTrigger(StrEnum):
    """Events constituting permanent benchmark discontinuation or non-representativeness."""

    OFFICIAL_DISCONTINUATION = "official_discontinuation"
    NON_REPRESENTATIVE_DECLARATION = "non_representative_declaration"
    ADMINISTRATION_TERMINATION = "administration_termination"
    REGULATORY_PROHIBITION = "regulatory_prohibition"
    LIQUIDITY_COLLAPSE = "liquidity_collapse"
    CUSTOM = "custom"


class CessationAction(StrEnum):
    """Contractual response to permanent benchmark cessation."""

    SUCCESSOR_BENCHMARK = "successor_benchmark"
    CONTRACTUAL_SUBSTITUTION = "contractual_substitution"
    BILATERAL_NEGOTIATION = "bilateral_negotiation"
    FALLBACK_CASCADE = "fallback_cascade"
    EARLY_TERMINATION = "early_termination"
    CUSTOM = "custom"


class SubstitutionBasis(StrEnum):
    """Contractual authority for substituting a replacement benchmark."""

    PRE_AGREED_SUCCESSOR = "pre_agreed_successor"
    ECONOMICALLY_EQUIVALENT = "economically_equivalent"
    ADMIN_RECOMMENDED = "admin_recommended"
    MUTUAL_AGREEMENT = "mutual_agreement"
    CALCULATION_AGENT_DETERMINATION = "calculation_agent_determination"
    CUSTOM = "custom"


class SubstitutionAdjustmentType(StrEnum):
    """Spread or basis adjustment methodology applied to a substitute benchmark."""

    NONE = "none"
    FIXED_SPREAD = "fixed_spread"
    HISTORICAL_MEDIAN_SPREAD = "historical_median_spread"
    HISTORICAL_MEAN_SPREAD = "historical_mean_spread"
    FORMULA = "formula"
    CUSTOM = "custom"
