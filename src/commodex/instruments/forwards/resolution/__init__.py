"""Forward instrument resolution (section 22.1).

Transforms contractual forward definitions into dated, observable-dependent
obligations at an explicit cutoff. Resolution is a dependency graph of steps
(periods, flexibility, quantities, the contractual determination, pricing,
delivery, settlement, obligations, lifecycle, exposures); each component is
resolved independently, so partly known forwards report what is known.
"""

from .actuals import (
    DEFAULT_DELIVERED_STATUSES,
    DeliveryActuals,
    gather_actuals,
    provider_quantity,
    resolve_actuals,
    validate_delivered_statuses,
)
from .dates import (
    fixing_date,
    resolution_cutoff,
    split_fixings,
)
from .delivery import (
    resolve_delivery,
)
from .engine import (
    DEFAULT_STEPS,
    ForwardResolutionEngine,
    ResolutionInputs,
    ResolutionState,
    ResolutionStep,
    resolve_forward,
)
from .flexibility import (
    granted_elections,
    resolve_flexibility,
)
from .obligations import (
    resolve_obligations,
)
from .periods import (
    resolve_periods,
)
from .pricing import (
    known_differential,
    resolve_pricing,
)
from .quantities import (
    resolve_quantities,
)
from .settlement import (
    resolve_settlement,
)

__all__ = [
    "DEFAULT_DELIVERED_STATUSES",
    "DEFAULT_STEPS",
    "DeliveryActuals",
    "ForwardResolutionEngine",
    "ResolutionInputs",
    "ResolutionState",
    "ResolutionStep",
    "fixing_date",
    "gather_actuals",
    "granted_elections",
    "known_differential",
    "provider_quantity",
    "resolution_cutoff",
    "resolve_actuals",
    "resolve_delivery",
    "resolve_flexibility",
    "resolve_forward",
    "resolve_obligations",
    "resolve_periods",
    "resolve_pricing",
    "resolve_quantities",
    "resolve_settlement",
    "split_fixings",
    "validate_delivered_statuses",
]
