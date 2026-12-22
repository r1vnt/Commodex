"""Multi-leg and packaged forwards, composed from ordinary forward contracts.

Every leg stays a complete forward with its own direction, quantity, price, location, maturity,
counterparties, credit arrangement and settlement. Structures add the relationships between legs, a
common unit for reporting, package settlement where the parties agreed it, and a revision history.
Spread and basket instruments that pay on a combined price belong to their own future packages.
"""

from __future__ import annotations

from .back_to_back import (
    ContractedMargin,
    back_to_back,
    chain_margins,
    contracted_margin,
    differences,
    intermediaries,
    trade_chain,
)
from .basis_packages import (
    basis_package,
)
from .blocks import (
    block,
    block_intervals,
)
from .calendar_spreads import (
    calendar_spread,
)
from .commodity_spreads import (
    intercommodity_spread,
)
from .linked_forwards import (
    ForwardLink,
    LinkRelation,
    linked_forwards,
    links_of,
)
from .location_spreads import (
    location_spread,
)
from .multi_leg import (
    ForwardStructure,
    PackageSettlementTerms,
    StructureKind,
    StructureLeg,
    multi_leg,
)
from .quality_spreads import (
    quality_spread,
)
from .seasonal_packages import (
    Season,
    seasonal_package,
)
from .strips import (
    ForwardStrip,
    StripAllocation,
    StripSettlement,
    generate_strip,
    settle_strip,
    strip_from_definitions,
    strip_structure,
)

__all__ = [
    "ContractedMargin",
    "ForwardLink",
    "ForwardStrip",
    "ForwardStructure",
    "LinkRelation",
    "PackageSettlementTerms",
    "Season",
    "StripAllocation",
    "StripSettlement",
    "StructureKind",
    "StructureLeg",
    "back_to_back",
    "basis_package",
    "block",
    "block_intervals",
    "calendar_spread",
    "chain_margins",
    "contracted_margin",
    "differences",
    "generate_strip",
    "intercommodity_spread",
    "intermediaries",
    "linked_forwards",
    "links_of",
    "location_spread",
    "multi_leg",
    "quality_spread",
    "seasonal_package",
    "settle_strip",
    "strip_from_definitions",
    "strip_structure",
    "trade_chain",
]
