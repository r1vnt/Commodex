"""Payoff settlement outcome infrastructure (Section 32)."""

from __future__ import annotations

from .cash import CashSettlementOutcome
from .conditional import ConditionalSettlementOutcome
from .currency_conversion import convert_cash_settlement_currency
from .entitlement import EntitlementSettlementOutcome
from .hybrid import HybridSettlementOutcome
from .instrument_creation import InstrumentCreationOutcome
from .outcome_mapping import map_payoff_result_to_settlement_outcome
from .physical import PhysicalSettlementOutcome
from .position_creation import PositionCreationOutcome
from .provisional import ProvisionalSettlementOutcome
from .residual import ResidualSettlementOutcome
from .rounding import apply_settlement_rounding
from .service import ServiceSettlementOutcome
from .types import (
    BaseSettlementOutcome,
    NoFurtherObligationOutcome,
    ObligationDirection,
    PositionDirection,
    SettlementOutcomeKind,
)
from .validation import (
    SettlementValidationIssue,
    SettlementValidationReport,
    validate_settlement_outcome,
)

__all__ = (
    "SettlementOutcomeKind",
    "PositionDirection",
    "ObligationDirection",
    "BaseSettlementOutcome",
    "NoFurtherObligationOutcome",
    "CashSettlementOutcome",
    "PhysicalSettlementOutcome",
    "EntitlementSettlementOutcome",
    "PositionCreationOutcome",
    "InstrumentCreationOutcome",
    "ServiceSettlementOutcome",
    "HybridSettlementOutcome",
    "ConditionalSettlementOutcome",
    "ProvisionalSettlementOutcome",
    "ResidualSettlementOutcome",
    "apply_settlement_rounding",
    "convert_cash_settlement_currency",
    "map_payoff_result_to_settlement_outcome",
    "SettlementValidationIssue",
    "SettlementValidationReport",
    "validate_settlement_outcome",
)
