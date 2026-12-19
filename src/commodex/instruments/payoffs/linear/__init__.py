"""Linear commodity payoff family: fixed, floating, forwards, futures, variation, swaps, rate-based, and FX (Section 7)."""

from __future__ import annotations

from .accreting import AccretingLinearPayoff
from .amortising import AmortisingLinearPayoff
from .base import (
    BaseLinearPayoff,
    CapFloorBounds,
    LinearDirection,
    LinearPeriodSpec,
    QuantityTier,
    QuotationScale,
    RoundingConfig,
    apply_cap_floor,
    apply_quantity_tiers,
    apply_quotation_scale,
    apply_rounding,
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)
from .basis import BasisSwapPayoff
from .cross_currency import CrossCurrencyLinearPayoff, CrossCurrencyStage
from .differential import PriceDifferentialPayoff
from .fixed import FixedPayoff, evaluate_fixed_payoff
from .fixed_floating import FixedFloatingSwapPayoff
from .floating import FloatingPayoff
from .floating_floating import FloatingFloatingSwapPayoff, FloatingLegBasis
from .forward import ForwardPayoff, evaluate_forward_payoff
from .futures import FuturesPayoff
from .indexed import IndexComponentSpec, IndexedLinearPayoff
from .multi_period import MultiPeriodLinearPayoff
from .periodic import PeriodicLinearPayoff
from .quantity_weighted import QuantityWeightedLinearPayoff, QuantityWeightedSlice
from .quanto import QuantoLinearPayoff
from .rate_based import DeliveryInterval, RateBasedLinearPayoff
from .validation import LinearValidationIssue, LinearValidationReport, validate_linear_payoff
from .variation import (
    VariationSettlementPayoff,
    evaluate_variation_series,
    evaluate_variation_settlement,
)

__all__ = (
    # Base & shared configuration
    "LinearDirection",
    "QuotationScale",
    "CapFloorBounds",
    "RoundingConfig",
    "QuantityTier",
    "LinearPeriodSpec",
    "BaseLinearPayoff",
    "validate_contract_multiplier",
    "resolve_linear_input",
    "apply_quotation_scale",
    "apply_quantity_tiers",
    "apply_cap_floor",
    "apply_rounding",
    "build_linear_result",
    # Single-leg & futures/variation payoffs
    "FixedPayoff",
    "evaluate_fixed_payoff",
    "FloatingPayoff",
    "ForwardPayoff",
    "evaluate_forward_payoff",
    "FuturesPayoff",
    "VariationSettlementPayoff",
    "evaluate_variation_settlement",
    "evaluate_variation_series",
    # Swaps, basis, differential & indexed
    "FixedFloatingSwapPayoff",
    "FloatingLegBasis",
    "FloatingFloatingSwapPayoff",
    "BasisSwapPayoff",
    "PriceDifferentialPayoff",
    "IndexComponentSpec",
    "IndexedLinearPayoff",
    # Rate-based, quantity-weighted, periodic & schedules
    "DeliveryInterval",
    "RateBasedLinearPayoff",
    "QuantityWeightedSlice",
    "QuantityWeightedLinearPayoff",
    "PeriodicLinearPayoff",
    "MultiPeriodLinearPayoff",
    "AmortisingLinearPayoff",
    "AccretingLinearPayoff",
    # FX & Quanto
    "QuantoLinearPayoff",
    "CrossCurrencyStage",
    "CrossCurrencyLinearPayoff",
    # Validation
    "LinearValidationIssue",
    "LinearValidationReport",
    "validate_linear_payoff",
)
