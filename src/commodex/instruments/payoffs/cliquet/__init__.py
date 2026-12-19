"""Cliquet payoffs — resetting returns, local caps/floors, and global caps/floors (Section 16.3)."""

from .base import (
    CliquetPeriodSpec,
    CliquetReturnDefinition,
    clip_return,
    compute_period_return,
)
from .cliquet import CliquetPayoff, evaluate_cliquet_series
from .validation import (
    CliquetValidationIssue,
    CliquetValidationReport,
    validate_cliquet_payoff,
)

__all__ = (
    "CliquetReturnDefinition",
    "CliquetPeriodSpec",
    "compute_period_return",
    "clip_return",
    "evaluate_cliquet_series",
    "CliquetPayoff",
    "CliquetValidationIssue",
    "CliquetValidationReport",
    "validate_cliquet_payoff",
)
