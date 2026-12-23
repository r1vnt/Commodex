"""Industrial commodity forwards (section 17).

Each family wraps one generic forward contract through
:class:`~.common.IndustrialForward`, which carries the shared specialised
terms: multi-period supply schedules and minimum orders, production batch
identity, composition and purity limits, packaging, quality acceptance,
price escalation and cost-indexed consideration, manufacturer and origin
references, substitution eligibility and scheduled capacity.

Long-term master supply agreements compose several of these forwards in the
dedicated Physical package.
"""

from .chemicals import (
    ChemicalForward,
    ChemicalType,
    valid_cas_number,
)
from .common import (
    AcceptanceDecision,
    AcceptanceStatus,
    AcceptanceTerms,
    BatchRequirements,
    CapacityRequirement,
    CostComponent,
    IndustrialForward,
    OrderTerms,
    PackagingRequirement,
    PeriodSupply,
    ProductionBatch,
    PurchaseOrder,
    SupplyProgramme,
    cost_indexed_price,
)
from .construction_materials import (
    ConstructionMaterial,
    ConstructionMaterialForward,
)
from .fertilisers import (
    FertiliserForward,
    FertiliserType,
    NutrientAnalysis,
)
from .forestry import (
    ForestryProduct,
    PieceSize,
    TimberForward,
)
from .industrial_gases import (
    GasSupplyCharges,
    GasSupplyMode,
    GasSupplyStatement,
    IndustrialGas,
    IndustrialGasForward,
)
from .petrochemicals import (
    KNOWN_PRODUCTS,
    PetrochemicalDelivery,
    PetrochemicalForward,
    PetrochemicalType,
)
from .plastics import (
    PlasticForward,
    Polymer,
    PolymerGrade,
)
from .pulp_and_paper import (
    PaperProduct,
    PulpAndPaperForward,
)
from .recycled_materials import (
    RecycledLoad,
    RecycledMaterial,
    RecycledMaterialForward,
    RecycledSource,
)
from .water import (
    WaterForward,
    WaterObligation,
    WaterRestriction,
)

__all__ = [
    "KNOWN_PRODUCTS",
    "AcceptanceDecision",
    "AcceptanceStatus",
    "AcceptanceTerms",
    "BatchRequirements",
    "CapacityRequirement",
    "ChemicalForward",
    "ChemicalType",
    "ConstructionMaterial",
    "ConstructionMaterialForward",
    "CostComponent",
    "FertiliserForward",
    "FertiliserType",
    "ForestryProduct",
    "GasSupplyCharges",
    "GasSupplyMode",
    "GasSupplyStatement",
    "IndustrialForward",
    "IndustrialGas",
    "IndustrialGasForward",
    "NutrientAnalysis",
    "OrderTerms",
    "PackagingRequirement",
    "PaperProduct",
    "PeriodSupply",
    "PetrochemicalDelivery",
    "PetrochemicalForward",
    "PetrochemicalType",
    "PieceSize",
    "PlasticForward",
    "Polymer",
    "PolymerGrade",
    "ProductionBatch",
    "PulpAndPaperForward",
    "PurchaseOrder",
    "RecycledLoad",
    "RecycledMaterial",
    "RecycledMaterialForward",
    "RecycledSource",
    "SupplyProgramme",
    "TimberForward",
    "WaterForward",
    "WaterObligation",
    "WaterRestriction",
    "cost_indexed_price",
    "valid_cas_number",
]
