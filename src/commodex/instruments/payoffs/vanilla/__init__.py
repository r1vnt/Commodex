"""Vanilla commodity option payoffs with strict intrinsic-vs-exercise separation and typed outcomes (Section 8)."""

from __future__ import annotations

from .base import (
    BaseVanillaPayoff,
    CashExerciseOutcome,
    FuturesExerciseOutcome,
    NoExerciseOutcome,
    OptionPositionSide,
    PhysicalExerciseOutcome,
    SwapExerciseOutcome,
    VanillaExerciseOutcome,
    VanillaSettlementMethod,
)
from .call import CallPayoff, evaluate_call_payoff
from .capped_call import CappedCallPayoff
from .capped_put import CappedPutPayoff
from .floored import FlooredVanillaPayoff
from .intrinsic import (
    IntrinsicValueResult,
    call_intrinsic,
    call_intrinsic_per_unit,
    compute_intrinsic_value,
    put_intrinsic,
    put_intrinsic_per_unit,
    spread_call_intrinsic,
    spread_put_intrinsic,
)
from .leveraged import LeveragedVanillaPayoff
from .multi_exercise import MultiExercisePayoff, MultiExerciseSlot
from .partial_exercise import PartialExercisePayoff
from .put import PutPayoff, evaluate_put_payoff
from .spread_call import SpreadCallPayoff
from .spread_put import SpreadPutPayoff
from .validation import VanillaValidationIssue, VanillaValidationReport, validate_vanilla_payoff

__all__ = (
    # Base & typed exercise outcomes
    "VanillaSettlementMethod",
    "OptionPositionSide",
    "CashExerciseOutcome",
    "PhysicalExerciseOutcome",
    "FuturesExerciseOutcome",
    "SwapExerciseOutcome",
    "NoExerciseOutcome",
    "VanillaExerciseOutcome",
    "BaseVanillaPayoff",
    # Pure intrinsic value (distinct from contractual exercise)
    "IntrinsicValueResult",
    "call_intrinsic_per_unit",
    "put_intrinsic_per_unit",
    "call_intrinsic",
    "put_intrinsic",
    "spread_call_intrinsic",
    "spread_put_intrinsic",
    "compute_intrinsic_value",
    # Vanilla payoff variants
    "CallPayoff",
    "evaluate_call_payoff",
    "PutPayoff",
    "evaluate_put_payoff",
    "SpreadCallPayoff",
    "SpreadPutPayoff",
    "CappedCallPayoff",
    "CappedPutPayoff",
    "FlooredVanillaPayoff",
    "LeveragedVanillaPayoff",
    "PartialExercisePayoff",
    "MultiExerciseSlot",
    "MultiExercisePayoff",
    # Validation
    "VanillaValidationIssue",
    "VanillaValidationReport",
    "validate_vanilla_payoff",
)
