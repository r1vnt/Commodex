"""Contractual forward pricing: unit-price rules, kept separate from how a contract settles.

Two roles stay distinct:

* **commercial purchase pricing**: the instrument's ``pricing_terms`` give the
  contractual unit price ``P`` the buyer pays for the commodity (fixed,
  floating, indexed, differential, average, escalating...). A physical
  forward's consideration is ``P x Q``.
* **financial settlement formulas**: a cash-settled forward compares a
  ``settlement_reference`` price rule with its contract price, paying
  ``Q (reference - P)`` to the long. A cash-settled average forward is
  ``Q (sum w_i S_i / sum w_i - K)``; a basis forward ``Q ((I_A - I_B) - K_B)``.

Every rule here builds an allowlisted Payoffs expression; resolution happens
through :func:`resolve_forward_price` (and :func:`determine_average` for
averages). Elections are accepted as supplied decisions: choosing an optimal
election belongs to the options and optimisation layers.
"""

from ..terms import ForwardPricingTerms
from .averaging import (
    AverageDetermination,
    AverageFallback,
    AverageFallbackPolicy,
    AverageFixingValue,
    AverageProgress,
    AverageStatus,
    AveragingBasis,
    FlowInterval,
    RevisedAverage,
    average_price,
    basis_average,
    determine_average,
    flow_average,
    period_average,
    revise_average,
    running_average,
    scheduled_average,
)
from .basis import basis_price
from .currency import QuotationConversion, comparable_price
from .deferred import deferred_price
from .differential import differential_price
from .escalation import escalating_price, time_tiered_price
from .fixed import fixed_price
from .floating import floating_price
from .formula import (
    PriceAdjustment,
    PriceFixing,
    PriceStatus,
    bounded_price,
    component_price,
    formula_price,
    get_fixings,
    resolve_forward_price,
)
from .index_substitution import with_substitutes
from .indexed import indexed_price, multi_index_price
from .location_adjustments import location_adjustment
from .price_elections import PriceElection, election_price
from .provisional import provisional_price
from .quality_adjustments import quality_adjustment
from .quantity_adjustments import quantity_adjustment, tiered_price

__all__ = [
    "AverageDetermination",
    "AverageFallback",
    "AverageFallbackPolicy",
    "AverageFixingValue",
    "AverageProgress",
    "AverageStatus",
    "AveragingBasis",
    "FlowInterval",
    "ForwardPricingTerms",
    "PriceAdjustment",
    "PriceElection",
    "PriceFixing",
    "PriceStatus",
    "QuotationConversion",
    "RevisedAverage",
    "average_price",
    "basis_average",
    "basis_price",
    "bounded_price",
    "comparable_price",
    "component_price",
    "deferred_price",
    "determine_average",
    "differential_price",
    "election_price",
    "escalating_price",
    "fixed_price",
    "floating_price",
    "flow_average",
    "formula_price",
    "get_fixings",
    "indexed_price",
    "location_adjustment",
    "multi_index_price",
    "period_average",
    "provisional_price",
    "quality_adjustment",
    "quantity_adjustment",
    "resolve_forward_price",
    "revise_average",
    "running_average",
    "scheduled_average",
    "tiered_price",
    "time_tiered_price",
    "with_substitutes",
]
