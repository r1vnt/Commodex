"""Interest-rate, financing, collateral, lease-rate, and discount-factor observables (Section 12).

Retains tenor, compounding convention, Core day-count convention, reference currency,
and publication basis on every rate observation. Curve construction and calibrated
discount-factor derivation belong in future Curves infrastructure.
"""

from __future__ import annotations

from .base import (
    BaseRateObservable,
    RateDefinitionProviderProtocol,
    RateDefinitionRegistry,
)
from .basis import create_rate_basis_spread, derive_rate_basis_spread
from .borrowing_rate import create_borrowing_rate
from .collateral_rate import apply_collateral_remuneration_rule, create_collateral_rate
from .compounding import (
    compounded_accrual_factor,
    rate_year_fraction,
    resolve_rate_day_count,
    simple_accrual_factor,
    to_basis_points,
    to_decimal_rate,
    to_percent_rate,
)
from .deposit_rate import create_deposit_rate
from .discount_factor import create_discount_factor
from .financing_rate import create_financing_rate
from .forward_rate import create_forward_rate
from .inflation_rate import create_inflation_rate
from .lease_rate import create_lease_rate
from .overnight import create_overnight_rate
from .reference_rate import create_reference_rate
from .repo_rate import create_repo_rate
from .term import create_term_rate
from .types import (
    CompoundingConvention,
    DiscountFactorObservation,
    ForwardRateObservation,
    RateBasisSpreadObservation,
    RateCategory,
    RateDefinition,
    RateObservation,
    RatePublicationBasis,
    RateQuotingUnit,
)
from .validation import (
    RateValidationIssue,
    RateValidationResult,
    validate_discount_factor,
    validate_forward_rate,
    validate_rate_observation,
)

__all__ = (
    # Core types & enums
    "RateCategory",
    "CompoundingConvention",
    "RatePublicationBasis",
    "RateQuotingUnit",
    "RateDefinition",
    "RateObservation",
    "DiscountFactorObservation",
    "ForwardRateObservation",
    "RateBasisSpreadObservation",
    "RateValidationIssue",
    "RateValidationResult",
    # External definition socket
    "BaseRateObservable",
    "RateDefinitionProviderProtocol",
    "RateDefinitionRegistry",
    # Compounding & Core day-count integration
    "to_decimal_rate",
    "to_percent_rate",
    "to_basis_points",
    "resolve_rate_day_count",
    "rate_year_fraction",
    "simple_accrual_factor",
    "compounded_accrual_factor",
    # Rate constructors (Section 12.1)
    "create_overnight_rate",
    "create_term_rate",
    "create_reference_rate",
    "create_financing_rate",
    "create_lease_rate",
    "create_repo_rate",
    "create_borrowing_rate",
    "create_deposit_rate",
    "create_collateral_rate",
    "apply_collateral_remuneration_rule",
    "create_discount_factor",
    "create_forward_rate",
    "create_inflation_rate",
    "create_rate_basis_spread",
    "derive_rate_basis_spread",
    # Validation
    "validate_rate_observation",
    "validate_discount_factor",
    "validate_forward_rate",
)
