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

from .conversion import (
    ConversionBatch,
    ConversionDateRule,
    ConversionPolicy,
    conversion_date_for,
    convert_cashflows,
    fx_requirement_for,
    requirements_for,
)
from .fx_fixings import (
    FXFixingPool,
    PendingFixing,
    fixing_date,
    pending_fixings,
)
from .multi_currency import (
    CurrencyValuationLine,
    ReportingValuation,
    currencies_of,
    currency_exposure,
    require_single_currency,
    split_by_currency,
    value_in_reporting_currency,
)
from .settlement_currency import (
    SettlementCurrencyDecision,
    SettlementCurrencyResult,
    SettlementCurrencySource,
    convert_to_settlement_currency,
    resolve_settlement_currency,
)
from .triangulation import (
    CrossRate,
    TriangularInconsistency,
    check_triangular_consistency,
    cross_rate,
    cross_rate_matrix,
    find_conversion_path,
    path_rate,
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
    # fixing pool
    "FXFixingPool",
    "PendingFixing",
    "fixing_date",
    "pending_fixings",
    # triangulation
    "CrossRate",
    "TriangularInconsistency",
    "find_conversion_path",
    "path_rate",
    "cross_rate",
    "cross_rate_matrix",
    "check_triangular_consistency",
    # batch conversion
    "ConversionDateRule",
    "ConversionPolicy",
    "ConversionBatch",
    "conversion_date_for",
    "fx_requirement_for",
    "requirements_for",
    "convert_cashflows",
    # multi-currency views
    "CurrencyValuationLine",
    "ReportingValuation",
    "currencies_of",
    "split_by_currency",
    "require_single_currency",
    "currency_exposure",
    "value_in_reporting_currency",
    # settlement currency
    "SettlementCurrencySource",
    "SettlementCurrencyDecision",
    "SettlementCurrencyResult",
    "resolve_settlement_currency",
    "convert_to_settlement_currency",
)
