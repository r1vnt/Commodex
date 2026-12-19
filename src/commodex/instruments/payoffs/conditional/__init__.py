"""Conditional and piecewise payoff structures with 3-valued Kleene logic (Sections 16 & 30.1)."""

from __future__ import annotations

from .all_of import AllOfCondition
from .any_of import AnyOfCondition
from .base import (
    ConditionEvaluation,
    ConditionProtocol,
    TruthValue,
    kleene_and,
    kleene_implies,
    kleene_not,
    kleene_or,
    kleene_xor,
    resolve_condition_value,
    resolve_numeric_value,
    trigger_from_truth,
    truth_from_trigger,
)
from .comparison import (
    ComparisonCondition,
    ComparisonOperator,
    evaluate_comparison_operator,
)
from .conditional_currency import ConditionalCurrencyPayoff
from .conditional_quantity import ConditionalQuantityPayoff
from .conditional_settlement import (
    ConditionalSettlementOutcome,
    ConditionalSettlementPayoff,
    SettlementBranchSpec,
)
from .conditions import AnyCondition, ExpressionCondition
from .event import EventCondition, StateCondition
from .if_else import ConditionalPayoff, IfElsePayoff
from .logical import LogicalCondition, LogicalOperator, NotCondition
from .multi_stage import MultiStageConditionalPayoff, StageRule
from .none_of import NoneOfCondition
from .piecewise import (
    ConditionalPiecewiseBranch,
    ConditionalPiecewisePayoff,
    OutsideRegionPolicy,
    PiecewiseInterval,
    PiecewisePayoff,
    PiecewiseRegion,
)
from .threshold import RangeCondition, StateThresholdCondition, ThresholdRuleCondition
from .validation import (
    ConditionalValidationIssue,
    ConditionalValidationReport,
    detect_piecewise_coverage_gaps,
    validate_conditional_payoff,
)

__all__ = (
    "TruthValue",
    "truth_from_trigger",
    "trigger_from_truth",
    "kleene_not",
    "kleene_and",
    "kleene_or",
    "kleene_xor",
    "kleene_implies",
    "resolve_condition_value",
    "resolve_numeric_value",
    "ConditionEvaluation",
    "ConditionProtocol",
    "ComparisonOperator",
    "evaluate_comparison_operator",
    "ComparisonCondition",
    "ThresholdRuleCondition",
    "RangeCondition",
    "StateThresholdCondition",
    "EventCondition",
    "StateCondition",
    "ExpressionCondition",
    "LogicalOperator",
    "LogicalCondition",
    "NotCondition",
    "AllOfCondition",
    "AnyOfCondition",
    "NoneOfCondition",
    "AnyCondition",
    "IfElsePayoff",
    "ConditionalPayoff",
    "StageRule",
    "MultiStageConditionalPayoff",
    "OutsideRegionPolicy",
    "PiecewiseInterval",
    "PiecewiseRegion",
    "PiecewisePayoff",
    "ConditionalPiecewiseBranch",
    "ConditionalPiecewisePayoff",
    "ConditionalQuantityPayoff",
    "ConditionalCurrencyPayoff",
    "ConditionalSettlementOutcome",
    "SettlementBranchSpec",
    "ConditionalSettlementPayoff",
    "ConditionalValidationIssue",
    "ConditionalValidationReport",
    "detect_piecewise_coverage_gaps",
    "validate_conditional_payoff",
)
