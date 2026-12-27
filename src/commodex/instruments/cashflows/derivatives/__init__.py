"""Derivative cashflows for forwards, futures, swaps, options, variation margin, exercise, and closeout."""

from __future__ import annotations

from .closeout import CloseoutComponentKind, CloseoutComponentSpec, CloseoutSpec, build_closeout_cashflows
from .exercise_settlement import (
    ExerciseOutcomeKind,
    ExerciseSettlementOutcome,
    PositionOutcomeEvent,
    build_exercise_settlement,
)
from .final_settlement import build_final_settlement_cashflow
from .forwards import ForwardCashFlowSpec, ForwardPeriodSpec, ForwardSettlementMode, build_forward_cashflows
from .futures import (
    FuturesCashFlowSpec,
    FuturesPeriodSnapshot,
    FuturesSettlementKind,
    FuturesSettlementSeriesResult,
    generate_futures_settlement_cashflows,
)
from .options import (
    OptionCashFlowSpec,
    OptionPremiumStyle,
    OptionStrategyResult,
    build_futures_style_option_premium_mtm,
    build_option_expiry_or_exercise,
    build_option_premium_cashflows,
    build_option_rebate_cashflow,
    build_option_strategy_cashflows,
)
from .periodic_settlement import PeriodicSettlementPeriod, build_periodic_settlement_cashflows
from .swaps import (
    SwapCashFlowSpec,
    SwapCategory,
    SwapCorrection,
    SwapLegSpec,
    SwapNettingGroup,
    SwapPeriodSpec,
    SwapSettlementResult,
    build_fixed_floating_swap_cashflow,
    correct_swap_period,
    generate_swap_cashflows,
)
from .variation_margin import (
    TradeFill,
    VariationMarginResult,
    calculate_settlement_correction,
    calculate_variation_margin,
)

__all__ = (
    # variation_margin
    "TradeFill",
    "VariationMarginResult",
    "calculate_variation_margin",
    "calculate_settlement_correction",
    # periodic / final / exercise
    "PeriodicSettlementPeriod",
    "build_periodic_settlement_cashflows",
    "build_final_settlement_cashflow",
    "ExerciseOutcomeKind",
    "PositionOutcomeEvent",
    "ExerciseSettlementOutcome",
    "build_exercise_settlement",
    # forwards
    "ForwardSettlementMode",
    "ForwardPeriodSpec",
    "ForwardCashFlowSpec",
    "build_forward_cashflows",
    # futures
    "FuturesSettlementKind",
    "FuturesPeriodSnapshot",
    "FuturesCashFlowSpec",
    "FuturesSettlementSeriesResult",
    "generate_futures_settlement_cashflows",
    # swaps
    "SwapCategory",
    "SwapLegSpec",
    "SwapPeriodSpec",
    "SwapCashFlowSpec",
    "SwapSettlementResult",
    "generate_swap_cashflows",
    "correct_swap_period",
    "SwapNettingGroup",
    "SwapCorrection",
    "build_fixed_floating_swap_cashflow",
    # options
    "OptionPremiumStyle",
    "OptionCashFlowSpec",
    "OptionStrategyResult",
    "build_option_premium_cashflows",
    "build_futures_style_option_premium_mtm",
    "build_option_expiry_or_exercise",
    "build_option_rebate_cashflow",
    "build_option_strategy_cashflows",
    # closeout
    "CloseoutComponentKind",
    "CloseoutComponentSpec",
    "CloseoutSpec",
    "build_closeout_cashflows",
)
