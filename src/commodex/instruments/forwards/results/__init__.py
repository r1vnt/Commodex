"""Forward resolution results (section 22.2).

Each component of a resolved forward (periods, flexibility, quantities,
pricing, delivery, settlement, lifecycle) carries its own status, its own
unresolved requirements and its own diagnostics. :class:`ForwardResolution`
assembles them with the generated obligations, cashflows and exposures;
:class:`ResolvedStructure` holds one resolution per structure leg.
"""

from .delivery_result import (
    DeliveryAllocation,
    ForwardDeliveryResult,
    LifecycleResult,
)
from .diagnostics import (
    ComponentStatus,
    Diagnostic,
    Requirement,
    RequirementKind,
    Severity,
    overall_status,
)
from .exposure_result import (
    ForwardExposureResult,
)
from .pricing_result import (
    ForwardPricingResult,
)
from .quantity_result import (
    ForwardElectionsView,
    ForwardFlexibilityResult,
    ForwardPeriodResult,
    ForwardQuantityResult,
)
from .resolved_forward import (
    COMPONENTS,
    ForwardResolution,
    ResolvedStructure,
)
from .settlement_result import (
    ForwardSettlementResult,
)

__all__ = [
    "COMPONENTS",
    "ComponentStatus",
    "DeliveryAllocation",
    "Diagnostic",
    "ForwardDeliveryResult",
    "ForwardElectionsView",
    "ForwardExposureResult",
    "ForwardFlexibilityResult",
    "ForwardPeriodResult",
    "ForwardPricingResult",
    "ForwardQuantityResult",
    "ForwardResolution",
    "ForwardSettlementResult",
    "LifecycleResult",
    "Requirement",
    "RequirementKind",
    "ResolvedStructure",
    "Severity",
    "overall_status",
]
