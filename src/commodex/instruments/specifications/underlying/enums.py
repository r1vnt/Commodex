"""Instrument reference classifications."""

from enum import StrEnum

from ..enums import UnderlyingType


class ReferenceSelection(StrEnum):
    FIXED_CONTRACT = "fixed_contract"
    FRONT_MONTH = "front_month"
    SECOND_MONTH = "second_month"
    RELATIVE_MONTH = "relative_month"
    DELIVERY_MATCHED = "delivery_matched"
    FIXED_PROMPT_DATE = "fixed_prompt_date"
    ROLLING = "rolling"
    BENCHMARK_OBSERVATION = "benchmark_observation"
    BASKET = "basket"
    EXTERNAL = "external"
