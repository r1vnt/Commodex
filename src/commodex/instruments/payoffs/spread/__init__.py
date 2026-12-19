"""Commodity spread payoffs: linear, call/put options, curve, energy, and processing margins (Section 13)."""

from __future__ import annotations

from .average_spread import AverageSpreadOptionPayoff
from .base import BaseSpreadPayoff, SpreadEvaluation, SpreadLegSpec, SpreadPayoffMode
from .basis import BasisSpreadPayoff
from .butterfly import ButterflySpreadPayoff
from .calendar import CalendarSpreadPayoff
from .clean_dark import CleanDarkSpreadPayoff
from .clean_spark import CleanSparkSpreadPayoff
from .condor import CondorSpreadPayoff
from .crack import CrackSpreadPayoff
from .crush import CrushSpreadPayoff
from .dark import DarkSpreadPayoff
from .freight import FreightSpreadPayoff
from .intercommodity import IntercommoditySpreadPayoff
from .interexchange import InterexchangeSpreadPayoff
from .interseason import InterseasonSpreadPayoff
from .linear import LinearSpreadPayoff
from .location import LocationSpreadPayoff
from .multi_leg import MultiLegSpreadPayoff
from .normalisation import LegNormalisationSpec, normalise_leg_price
from .processing import ProcessingInputLeg, ProcessingOutputLeg, ProcessingSpreadPayoff
from .quality import QualitySpreadPayoff
from .ratio import RatioSpreadPayoff
from .refining import RefiningSpreadPayoff
from .spark import SparkSpreadPayoff
from .spread_call import SpreadCallOptionPayoff
from .spread_put import SpreadPutOptionPayoff
from .validation import SpreadValidationIssue, SpreadValidationReport, validate_spread_payoff
from .weighted_spread import WeightedSpreadPayoff

__all__ = (
    # Normalisation & base
    "LegNormalisationSpec",
    "normalise_leg_price",
    "SpreadPayoffMode",
    "SpreadLegSpec",
    "SpreadEvaluation",
    "BaseSpreadPayoff",
    # Generic spreads & spread options
    "LinearSpreadPayoff",
    "SpreadCallOptionPayoff",
    "SpreadPutOptionPayoff",
    "AverageSpreadOptionPayoff",
    "WeightedSpreadPayoff",
    "MultiLegSpreadPayoff",
    # Market & curve spreads
    "CalendarSpreadPayoff",
    "InterseasonSpreadPayoff",
    "LocationSpreadPayoff",
    "BasisSpreadPayoff",
    "QualitySpreadPayoff",
    "IntercommoditySpreadPayoff",
    "InterexchangeSpreadPayoff",
    "FreightSpreadPayoff",
    "RatioSpreadPayoff",
    "ButterflySpreadPayoff",
    "CondorSpreadPayoff",
    # Energy & industrial processing spreads
    "ProcessingOutputLeg",
    "ProcessingInputLeg",
    "ProcessingSpreadPayoff",
    "CrackSpreadPayoff",
    "RefiningSpreadPayoff",
    "CrushSpreadPayoff",
    "SparkSpreadPayoff",
    "DarkSpreadPayoff",
    "CleanSparkSpreadPayoff",
    "CleanDarkSpreadPayoff",
    # Validation
    "SpreadValidationIssue",
    "SpreadValidationReport",
    "validate_spread_payoff",
)
