"""Calendar-backed forward windows and contractual strip allocations."""

from .delivery_periods import as_delivery_period, delivery_dates, resolve_delivery_period
from .effective_dates import ForwardPeriods
from .forward_starting import bind_periods
from .overlapping import strip_coverage
from .pricing_periods import resolve_forward_pricing_period
from .strips import StripAllocation, StripSettlement, StripSettlementResult, generate_strip, settle_strip
from .tenors import resolve_forward_tenor

__all__ = [
    "ForwardPeriods", "bind_periods", "resolve_forward_tenor", "resolve_delivery_period",
    "resolve_forward_pricing_period", "as_delivery_period", "delivery_dates", "strip_coverage",
    "StripAllocation", "StripSettlement", "StripSettlementResult", "generate_strip", "settle_strip",
]
