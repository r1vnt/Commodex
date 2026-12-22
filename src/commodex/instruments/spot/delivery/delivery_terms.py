"""Explicit commercial allocations, independent of title and payment conditions.

The classes now live in :mod:`commodex.instruments.base.delivery` so every
instrument family shares them; Spot re-exports them here unchanged.
"""

from ....core.conventions.delivery import IncotermResponsibilities
from ...base.delivery import CommercialDeliveryTerms, IncotermTerms

__all__ = ["CommercialDeliveryTerms", "IncotermResponsibilities", "IncotermTerms"]
