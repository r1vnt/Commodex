"""Option and commodity hedging payoff strategies (Section 29)."""

from __future__ import annotations

from .base import (
    BaseStrategyPayoff,
    StrategyLeg,
    StrategySide,
    make_call_leg,
    make_put_leg,
    make_underlying_floating_leg,
)
from .butterfly import ButterflyPayoff
from .call_spread import CallSpreadPayoff
from .collar import CollarPayoff, CollarPerspective
from .condor import CondorPayoff
from .covered_option import CoveredOptionPayoff
from .custom import CustomStrategyPayoff
from .fence import FencePayoff
from .iron_butterfly import IronButterflyPayoff
from .iron_condor import IronCondorPayoff
from .multi_period import MultiPeriodStrategyPayoff, StrategyPeriodLeg
from .participating_forward import ParticipatingForwardPayoff
from .protective_option import ProtectiveOptionPayoff
from .put_spread import PutSpreadPayoff
from .ratio_spread import RatioSpreadPayoff
from .risk_reversal import RiskReversalPayoff
from .seagull import SeagullPayoff
from .straddle import StraddlePayoff
from .strangle import StranglePayoff
from .synthetic_forward import SyntheticForwardPayoff
from .three_way_collar import ThreeWayCollarPayoff
from .validation import (
    StrategyValidationIssue,
    StrategyValidationReport,
    validate_strategy_payoff,
)
from .vertical_spread import VerticalSpreadPayoff

__all__ = (
    "StrategySide",
    "StrategyLeg",
    "make_call_leg",
    "make_put_leg",
    "make_underlying_floating_leg",
    "BaseStrategyPayoff",
    "VerticalSpreadPayoff",
    "CallSpreadPayoff",
    "PutSpreadPayoff",
    "StraddlePayoff",
    "StranglePayoff",
    "ButterflyPayoff",
    "CondorPayoff",
    "IronButterflyPayoff",
    "IronCondorPayoff",
    "RatioSpreadPayoff",
    "RiskReversalPayoff",
    "CollarPerspective",
    "CollarPayoff",
    "ThreeWayCollarPayoff",
    "FencePayoff",
    "SeagullPayoff",
    "ParticipatingForwardPayoff",
    "SyntheticForwardPayoff",
    "ProtectiveOptionPayoff",
    "CoveredOptionPayoff",
    "StrategyPeriodLeg",
    "MultiPeriodStrategyPayoff",
    "CustomStrategyPayoff",
    "StrategyValidationIssue",
    "StrategyValidationReport",
    "validate_strategy_payoff",
)
