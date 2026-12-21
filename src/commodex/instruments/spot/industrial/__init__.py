"""Physical industrial spot contracts and their Core material specifications."""

from .chemicals import ChemicalSolutionAssay, ChemicalSpot, ChemicalType
from .common import IndustrialMeasure, IndustrialSpot, IndustrialTerms, QuantityReferenceConditions
from .construction_materials import (
    AggregateAssay, CementClinkerAssay, ConstructionMaterial, ConstructionMaterialSpot, RefractoryMaterialAssay,
)
from .fertilisers import FertiliserSpot, FertiliserType, FertilizerAssay
from .forestry import ForestryProduct, ForestrySpot, TimberAssay, TimberQualitySpec
from .industrial_gases import IndustrialGas, IndustrialGasAssay, IndustrialGasSpot
from .petrochemicals import PetrochemAssay, PetrochemicalSpot, PetrochemicalType
from .plastics import PlasticSpot, Polymer, PolymerAssay
from .pulp_and_paper import PaperAssay, PaperProduct, PulpAndPaperSpot, PulpLumberAssay
from .recycled_materials import RecycledMaterial, RecycledMaterialSpot, RecycledPolymerAssay
from .water import WaterAssay, WaterSpot
