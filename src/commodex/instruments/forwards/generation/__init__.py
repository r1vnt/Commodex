"""Integration of forwards with the shared instrument infrastructure (section 24).

:class:`Forward` (and the same methods on a forward contract) exposes
``required_observables``, ``required_inputs``, ``generate_lifecycle``,
``generate_obligations``, ``generate_payoffs``, ``generate_cashflows``,
``generate_exposures`` and ``resolve``. Obligations and cashflows reuse the
settlement builders; lifecycle events use the section 12 forward event
definitions; exposures use the section 21 builders; payoffs point at the
Payoffs expressions already on the pricing terms. Nothing here values or
prices the forward.
"""

from .api import (
    Forward,
    forward,
)
from .cashflows import (
    PaymentProjection,
    cashflow_collection,
    combined_cashflows,
    payment_projections,
    split_amount,
)
from .exposures import (
    generate_exposures,
)
from .lifecycle import (
    generate_lifecycle,
)
from .obligations import (
    generate_transfers,
    obligation_prefix,
)
from .observables import (
    ObservableNeed,
    declared_observations,
    observable_needs,
    pending_observations,
)
from .payoffs import (
    PayoffDefinition,
    payoff_definitions,
    payoff_references,
)

__all__ = [
    "Forward",
    "ObservableNeed",
    "PaymentProjection",
    "PayoffDefinition",
    "cashflow_collection",
    "combined_cashflows",
    "declared_observations",
    "forward",
    "generate_exposures",
    "generate_lifecycle",
    "generate_transfers",
    "obligation_prefix",
    "observable_needs",
    "payment_projections",
    "payoff_definitions",
    "payoff_references",
    "pending_observations",
    "split_amount",
]
