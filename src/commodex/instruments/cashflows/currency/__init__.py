"""Multi-currency cashflow roles, strict FX fixing conversion, triangulation, substitution, and multi-level rounding."""

from __future__ import annotations

from .fx import (
    CashFlowFXConversionOutcome,
    ContractualFixedFXRate,
    FXConversionResult,
    FXFixingRequirement,
    FXRateBasis,
    TriangulationLeg,
    convert_cashflow_currency,
    resolve_fx_conversion,
)
from .roles import (
    CurrencyRole,
    MultiCurrencyProfile,
)
from .rounding import (
    ConsiderationRoundingResult,
    LevelRoundingRule,
    RoundingAuditRecord,
    RoundingLevel,
    RoundingSchedule,
    round_decimal_value,
    round_monetary_value,
)
from .substitution import (
    CurrencySplitLeg,
    CurrencySubstitutionOutcome,
    CurrencySubstitutionRule,
    CurrencySubstitutionTrigger,
    MultiCurrencySplitResult,
    split_cashflow_payment_currencies,
    substitute_cashflow_currency,
)

__all__ = (
    # roles
    "CurrencyRole",
    "MultiCurrencyProfile",
    # rounding
    "RoundingLevel",
    "LevelRoundingRule",
    "RoundingAuditRecord",
    "ConsiderationRoundingResult",
    "RoundingSchedule",
    "round_decimal_value",
    "round_monetary_value",
    # fx
    "FXRateBasis",
    "ContractualFixedFXRate",
    "FXFixingRequirement",
    "TriangulationLeg",
    "FXConversionResult",
    "CashFlowFXConversionOutcome",
    "resolve_fx_conversion",
    "convert_cashflow_currency",
    # splits & substitutions
    "CurrencySplitLeg",
    "MultiCurrencySplitResult",
    "split_cashflow_payment_currencies",
    "CurrencySubstitutionTrigger",
    "CurrencySubstitutionRule",
    "CurrencySubstitutionOutcome",
    "substitute_cashflow_currency",
)
