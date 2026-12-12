"""Stable user-facing Commodex unit, conversion, policy, and assay interfaces."""
from __future__ import annotations

from commodex.core.units.assays.agriculture.feedstocks import EthanolFeedstockAssay, OilseedCrushAssay
from commodex.core.units.assays.agriculture.fibres import CottonSeedLintAssay, WoolAssay
from commodex.core.units.assays.agriculture.forestry import PulpLumberAssay
from commodex.core.units.assays.agriculture.grains import GrainAssay
from commodex.core.units.assays.agriculture.livestock import LivestockDairyAssay
from commodex.core.units.assays.agriculture.oilseeds import OilseedAssay
from commodex.core.units.assays.agriculture.poultry import PoultryEggAssay
from commodex.core.units.assays.agriculture.rice import RiceAssay
from commodex.core.units.assays.agriculture.rubber import RubberAssay
from commodex.core.units.assays.agriculture.seafood import SeafoodAssay
from commodex.core.units.assays.agriculture.softs import SoftsAssay
from commodex.core.units.assays.agriculture.vegetable_oils import OliveOilAssay, VegetableOilAssay
from commodex.core.units.assays.base import MaterialSpec, MaterialSpecification
from commodex.core.units.assays.energy.biofuels import BiofuelAssay, CleanFuelAssay
from commodex.core.units.assays.energy.biomass import BiomassAssay
from commodex.core.units.assays.energy.bitumen import BitumenAssay
from commodex.core.units.assays.energy.coal import CoalAssay
from commodex.core.units.assays.energy.hydrogen import HydrogenAssay
from commodex.core.units.assays.energy.natural_gas import GasAssay
from commodex.core.units.assays.energy.ngl import NGLAssay
from commodex.core.units.assays.energy.nuclear import UraniumAssay
from commodex.core.units.assays.energy.petcoke import PetcokeAssay
from commodex.core.units.assays.energy.petroleum import CrudeAssay, LiquidCorrectionMethod, LiquidProductSpec, LiquidState
from commodex.core.units.assays.energy.refining import RefineryCrudeAssay
from commodex.core.units.assays.environmental.carbon_dioxide import CarbonDioxideAssay
from commodex.core.units.assays.environmental.water import WaterAssay
from commodex.core.units.assays.industrial.chemicals import ChemicalAssay
from commodex.core.units.assays.industrial.fertilisers import FertilizerAssay
from commodex.core.units.assays.industrial.industrial_gases import IndustrialGasAssay
from commodex.core.units.assays.industrial.petrochemicals import PetrochemAssay
from commodex.core.units.assays.metals.alloys import MetalAlloyAssay
from commodex.core.units.assays.metals.battery_materials import BatteryMaterialAssay
from commodex.core.units.assays.metals.ferroalloys import FerroalloyAssay
from commodex.core.units.assays.metals.ores import BulkOreAssay, OreAssay
from commodex.core.units.assays.metals.precious_metals import BullionAssay
from commodex.core.units.assays.metals.refined_metals import RefinedMetalAssay
from commodex.core.units.composition import CompositionBasis, MaterialComposition, MaterialProperties
from commodex.core.units.config import ConversionPolicy, conversion_policy, get_conversion_policy, load_desk_config, resolve_conversion_policy, set_conversion_policy
from commodex.core.units.conversions import convert
from commodex.core.units.exceptions import AmbiguousUnitError, CommodityUnitError, ConversionConvergenceError, IncompatibleAnalyticalBasisError, IncompatibleCommodityError, InvalidPhysicalStateError, MissingAssayError, MissingFXRateError, MissingReferenceConditionsError, RegistryFrozenError, RegistryVersionMismatchError, StandardsApplicabilityError, UnsupportedConversionError
from commodex.core.units.heat_content import HeatContentAssay
from commodex.core.units.processing import ProcessingSpecification
from commodex.core.units.provenance import ConversionClassification, ConversionResult
from commodex.core.units.quote_parser import parse_quote
from commodex.core.units.reference_conditions import GasReferenceConditions, ReferenceConditions
from commodex.core.units.registry import ForeignRegistryError, Q_, Quantity, RegistryCompatibilityError, Unit, format_quantity, freeze_registry, get_registry, is_registry_frozen, parse_quantity, parse_unit, ureg
from commodex.core.units.requests import ConversionRequest, CustodyTransferRequest, FinancialConversionRequest, GasConversionRequest, PhysicalConversionRequest, ProcessingConversionRequest, ThermalConversionRequest
from commodex.core.units.types import ExposureQuantity, PhysicalQuantity, PositionQuantity

INTERFACE_LEVEL = "public"
INTERFACE_TIERS = ("public", "advanced", "experimental", "internal")


def __getattr__(name: str):
    """Resolve deprecated top-level lookups from advanced or experimental tiers."""
    import warnings
    from importlib import import_module
    if name in {'advanced', 'experimental'}:
        return import_module(f'{__name__}.{name}')
    advanced = import_module(f'{__name__}.advanced')
    experimental = import_module(f'{__name__}.experimental')

    if name in experimental.__all__:
        warnings.warn(
            f"Importing {name!r} from {__name__!r} is deprecated; import from 'commodex.core.units.experimental' instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return getattr(experimental, name)
    if name in advanced.__all__:
        warnings.warn(
            f"Importing {name!r} from {__name__!r} is deprecated; import from 'commodex.core.units.advanced' instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return getattr(advanced, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = ('AmbiguousUnitError', 'BatteryMaterialAssay', 'BiofuelAssay', 'BiomassAssay', 'BitumenAssay', 'BulkOreAssay', 'BullionAssay', 'CarbonDioxideAssay', 'ChemicalAssay', 'CleanFuelAssay', 'CoalAssay', 'CommodityUnitError', 'CompositionBasis', 'ConversionClassification', 'ConversionConvergenceError', 'ConversionPolicy', 'ConversionRequest', 'ConversionResult', 'CottonSeedLintAssay', 'CrudeAssay', 'CustodyTransferRequest', 'EthanolFeedstockAssay', 'ExposureQuantity', 'FerroalloyAssay', 'FertilizerAssay', 'FinancialConversionRequest', 'ForeignRegistryError', 'GasAssay', 'GasConversionRequest', 'GasReferenceConditions', 'GrainAssay', 'HeatContentAssay', 'HydrogenAssay', 'IncompatibleAnalyticalBasisError', 'IncompatibleCommodityError', 'IndustrialGasAssay', 'InvalidPhysicalStateError', 'LiquidCorrectionMethod', 'LiquidProductSpec', 'LiquidState', 'LivestockDairyAssay', 'MaterialComposition', 'MaterialProperties', 'MaterialSpec', 'MaterialSpecification', 'MetalAlloyAssay', 'MissingAssayError', 'MissingFXRateError', 'MissingReferenceConditionsError', 'NGLAssay', 'OilseedAssay', 'OilseedCrushAssay', 'OliveOilAssay', 'OreAssay', 'PetcokeAssay', 'PetrochemAssay', 'PhysicalConversionRequest', 'PhysicalQuantity', 'PositionQuantity', 'PoultryEggAssay', 'ProcessingConversionRequest', 'ProcessingSpecification', 'PulpLumberAssay', 'Q_', 'Quantity', 'ReferenceConditions', 'RefinedMetalAssay', 'RefineryCrudeAssay', 'RegistryCompatibilityError', 'RegistryFrozenError', 'RegistryVersionMismatchError', 'RiceAssay', 'RubberAssay', 'SeafoodAssay', 'SoftsAssay', 'StandardsApplicabilityError', 'ThermalConversionRequest', 'Unit', 'UnsupportedConversionError', 'UraniumAssay', 'VegetableOilAssay', 'WaterAssay', 'WoolAssay', 'conversion_policy', 'convert', 'format_quantity', 'freeze_registry', 'get_conversion_policy', 'get_registry', 'is_registry_frozen', 'load_desk_config', 'parse_quantity', 'parse_quote', 'parse_unit', 'resolve_conversion_policy', 'set_conversion_policy', 'ureg')
