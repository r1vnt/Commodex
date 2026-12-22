"""Calculational cashflow aggregation, grouping, totals, time and tenor bucketing, consolidation,
and validated contractual payment netting."""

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

from .bucketing import (
    STANDARD_LIQUIDITY_LADDER,
    UNSCHEDULED_BUCKET,
    BucketAssignment,
    BucketProfileRow,
    TenorBucket,
    assign_tenor_bucket,
    bucket_cashflows,
    bucket_profile,
    validate_ladder,
)
from .consolidation import (
    CONSOLIDATED_FROM,
    ConsolidatedCashFlow,
    ConsolidationResult,
    consolidate_cashflows,
    consolidation_key,
    latest_revisions,
)
from .grouping import (
    group_by_counterparty_pair,
    group_cashflows,
    index_by_id,
    partition_cashflows,
)
from .payment_netting import (
    NettingBenefit,
    PaymentNettingRun,
    netting_benefit,
    route_by_agreement,
    run_payment_netting,
)
from .totals import (
    GrossTotals,
    currency_totals,
    gross_totals,
    net_total,
    totals_by,
    totals_by_certainty,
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
    # grouping
    "group_cashflows",
    "group_by_counterparty_pair",
    "partition_cashflows",
    "index_by_id",
    # totals
    "GrossTotals",
    "currency_totals",
    "gross_totals",
    "net_total",
    "totals_by",
    "totals_by_certainty",
    # tenor and calendar bucketing
    "STANDARD_LIQUIDITY_LADDER",
    "UNSCHEDULED_BUCKET",
    "TenorBucket",
    "BucketAssignment",
    "BucketProfileRow",
    "validate_ladder",
    "assign_tenor_bucket",
    "bucket_cashflows",
    "bucket_profile",
    # consolidation
    "CONSOLIDATED_FROM",
    "ConsolidatedCashFlow",
    "ConsolidationResult",
    "consolidation_key",
    "consolidate_cashflows",
    "latest_revisions",
    # multi-agreement payment netting
    "PaymentNettingRun",
    "NettingBenefit",
    "route_by_agreement",
    "run_payment_netting",
    "netting_benefit",
)
