"""Enumerations for cashflow generation sources, incremental reconciliation categories, and diagnostics."""

from __future__ import annotations

from enum import StrEnum

__all__ = (
    "CashFlowGenerationSource",
    "IncrementalChangeKind",
    "RevisionHandlingMode",
    "DiagnosticSeverity",
    "NonMonetaryOutcomeKind",
)


class CashFlowGenerationSource(StrEnum):
    """Supported upstream contractual, operational, or market sources consumed by the generation engine."""

    PAYOFF_OUTCOME = "payoff_outcome"
    LIFECYCLE_EVENT = "lifecycle_event"
    PAYMENT_SCHEDULE = "payment_schedule"
    DELIVERY_OBLIGATION = "delivery_obligation"
    EXERCISE_OUTCOME = "exercise_outcome"
    CONTRACTUAL_FORMULA = "contractual_formula"
    EXTERNAL_PAYMENT_RECORD = "external_payment_record"
    REVISED_OBSERVATION = "revised_observation"
    SETTLEMENT_OBLIGATION = "settlement_obligation"


class IncrementalChangeKind(StrEnum):
    """Classification of each obligation/cashflow delta across incremental re-evaluation."""

    NEW_OBLIGATION = "new_obligation"
    RESOLVED_EXISTING = "resolved_existing"
    SUPERSEDED_PROJECTION = "superseded_projection"
    ADJUSTMENT_TO_DETERMINED = "adjustment_to_determined"
    CONTRACTUAL_CANCELLATION = "contractual_cancellation"
    UNCHANGED = "unchanged"


class RevisionHandlingMode(StrEnum):
    """How a revised observation impacting an already-determined cashflow is reflected."""

    DELTA_ADJUSTMENT = "delta_adjustment"
    SUPERSEDE_AND_REPLACE = "supersede_and_replace"


class DiagnosticSeverity(StrEnum):
    """Severity level for generation engine diagnostics and warnings."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class NonMonetaryOutcomeKind(StrEnum):
    """Non-monetary outcomes preserved alongside cashflow generation without converting them to cash."""

    PHYSICAL_DELIVERY = "physical_delivery"
    POSITION_ESTABLISHMENT = "position_establishment"
    REGISTRY_ENTITLEMENT = "registry_entitlement"
    NON_CASH_COLLATERAL = "non_cash_collateral"
    MAKE_UP_ENTITLEMENT = "make_up_entitlement"
    BALANCE_ADJUSTMENT = "balance_adjustment"
    OTHER = "other"
