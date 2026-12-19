"""Exchange payoffs — Margrabe cash-equivalent and physical/entitlement exchanges (Section 14.3)."""

from .base import (
    ExchangeApplication,
    ExchangeLegSpec,
    ExchangeObligationOutcome,
    ExchangePayoff,
    ExchangeSettlementMode,
)
from .margrabe import MargrabeExchangePayoff, evaluate_margrabe_exchange
from .substitution import (
    CommoditySubstitutionPayoff,
    GradeExchangePayoff,
    IntercommodityConversionPayoff,
    LocationExchangePayoff,
)
from .validation import (
    ExchangeValidationIssue,
    ExchangeValidationReport,
    validate_exchange_payoff,
)

__all__ = (
    "ExchangeSettlementMode",
    "ExchangeApplication",
    "ExchangeLegSpec",
    "ExchangeObligationOutcome",
    "ExchangePayoff",
    "evaluate_margrabe_exchange",
    "MargrabeExchangePayoff",
    "CommoditySubstitutionPayoff",
    "GradeExchangePayoff",
    "LocationExchangePayoff",
    "IntercommodityConversionPayoff",
    "ExchangeValidationIssue",
    "ExchangeValidationReport",
    "validate_exchange_payoff",
)
