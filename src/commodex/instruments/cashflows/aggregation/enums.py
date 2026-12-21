"""Enumerations for cashflow aggregation dimensions, time buckets, netting types, and validation rejections."""

from __future__ import annotations

from enum import StrEnum

__all__ = (
    "AggregationDimension",
    "TimeBucketGranularity",
    "NettingType",
    "NettingRejectionReason",
)


class AggregationDimension(StrEnum):
    """Grouping keys supported by calculational cashflow aggregation."""

    INSTRUMENT = "instrument"
    INSTRUMENT_FAMILY = "instrument_family"
    COMMODITY = "commodity"
    COUNTERPARTY = "counterparty"
    CURRENCY = "currency"
    CONTRACTUAL_AGREEMENT = "contractual_agreement"
    LEGAL_ENTITY = "legal_entity"
    PORTFOLIO_REFERENCE = "portfolio_reference"
    CLEARING_VENUE = "clearing_venue"
    DELIVERY_LOCATION = "delivery_location"
    PAYMENT_DATE = "payment_date"
    CASHFLOW_CATEGORY = "cashflow_category"
    PAYMENT_STATUS = "payment_status"
    SCENARIO = "scenario"
    SETTLEMENT_ACCOUNT = "settlement_account"


class TimeBucketGranularity(StrEnum):
    """Time bucket granularities for liquidity, schedule, and cashflow profiling."""

    INTRADAY = "intraday"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEASONAL = "seasonal"
    CALENDAR_YEAR = "calendar_year"
    CUSTOM = "custom"


class NettingType(StrEnum):
    """Distinction between calculational arithmetic netting and legally/contractually governed payment netting."""

    SAME_CURRENCY_ARITHMETIC = "same_currency_arithmetic"
    INSTRUMENT_LEG = "instrument_leg"
    BILATERAL_PAYMENT = "bilateral_payment"
    MULTI_TRANSACTION = "multi_transaction"
    CLEARING = "clearing"
    CROSS_CURRENCY = "cross_currency"
    CLOSEOUT = "closeout"

    @property
    def modifies_payment_obligation(self) -> bool:
        """True for contractual/clearing/closeout netting; False for reporting-only arithmetic netting."""
        return self is not NettingType.SAME_CURRENCY_ARITHMETIC


class NettingRejectionReason(StrEnum):
    """Explicit validation failure reason when a cashflow cannot be included in contractual payment netting."""

    MISSING_AGREEMENT = "missing_agreement"
    AGREEMENT_MISMATCH = "agreement_mismatch"
    UNENFORCEABLE_AGREEMENT = "unenforceable_agreement"
    LEGAL_ENTITY_INCOMPATIBLE = "legal_entity_incompatible"
    CURRENCY_INCOMPATIBLE = "currency_incompatible"
    MISSING_FX_CONVERSION_RULE = "missing_fx_conversion_rule"
    PAYMENT_DATE_MISSING = "payment_date_missing"
    PAYMENT_DATE_INCOMPATIBLE = "payment_date_incompatible"
    SETTLEMENT_METHOD_INCOMPATIBLE = "settlement_method_incompatible"
    NETTING_ELIGIBILITY_DENIED = "netting_eligibility_denied"
    CONTRACTUAL_RESTRICTION = "contractual_restriction"
    NOT_DETERMINED = "not_determined"
    INACTIVE_STATUS = "inactive_status"
    CLEARING_HOUSE_MISMATCH = "clearing_house_mismatch"
    INSTRUMENT_MISMATCH = "instrument_mismatch"
