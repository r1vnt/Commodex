"""Chooser payoffs — contractual selection between alternative payoff rights (Section 16)."""

from .base import ChooserBranch, ChooserPayoff, ChooserSelection
from .chooser import build_simple_chooser
from .validation import (
    ChooserValidationIssue,
    ChooserValidationReport,
    validate_chooser_payoff,
)

__all__ = (
    "ChooserSelection",
    "ChooserBranch",
    "ChooserPayoff",
    "build_simple_chooser",
    "ChooserValidationIssue",
    "ChooserValidationReport",
    "validate_chooser_payoff",
)
