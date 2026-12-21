"""Spot results. Load aggregate views lazily while pricing and resolution initialise."""

from .diagnostics import SpotDiagnostic, SpotRequirement, SpotResolutionStatus
from .pricing_result import PriceStatus, SpotPricingResult

__all__ = [
    "ResolvedSpotInstrument", "SpotResolutionResult", "SpotResolutionStatus", "SpotDiagnostic",
    "SpotRequirement", "SpotDeliveryResult", "SpotQuantityResult", "SpotPricingResult",
    "SpotSettlementResult", "PriceStatus",
]


def __getattr__(name):
    if name in __all__:
        from . import resolved_spot

        return getattr(resolved_spot, name)
    raise AttributeError(name)
