"""Calculational cashflow aggregation, time bucketing, and validated contractual payment netting."""

from __future__ import annotations

from .aggregator import (
    AggregationBucket,
    AggregationResult,
    CurrencyAggregateTotals,
    aggregate_by_time_bucket,
    aggregate_cashflows,
    extract_dimension_value,
)
from .buckets import (
    CustomDateBucket,
    TimeBucket,
    assign_time_bucket,
)
from .enums import (
    AggregationDimension,
    NettingRejectionReason,
    NettingType,
    TimeBucketGranularity,
)
from .netting import (
    CrossCurrencyNettingRule,
    NetPaymentInstruction,
    NettingAgreementRule,
    NettingExclusion,
    NettingResult,
    execute_netting,
    net_instrument_legs,
)

__all__ = (
    # enums
    "AggregationDimension",
    "TimeBucketGranularity",
    "NettingType",
    "NettingRejectionReason",
    # time buckets
    "CustomDateBucket",
    "TimeBucket",
    "assign_time_bucket",
    # calculational aggregation
    "CurrencyAggregateTotals",
    "AggregationBucket",
    "AggregationResult",
    "extract_dimension_value",
    "aggregate_cashflows",
    "aggregate_by_time_bucket",
    # contractual payment netting
    "CrossCurrencyNettingRule",
    "NettingAgreementRule",
    "NettingExclusion",
    "NetPaymentInstruction",
    "NettingResult",
    "execute_netting",
    "net_instrument_legs",
)
