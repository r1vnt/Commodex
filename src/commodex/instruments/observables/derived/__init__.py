"""Derived observables package (Section 33).

Constructs deterministic derived observations (midpoints, spreads, clean spark margins,
baskets, weighted averages, HDD/CDD indices, inventory changes, imbalances, efficiency,
emissions intensity, conversions, and safe declarative expressions / registered callables)
with full input/parameter provenance, cycle detection, and deterministic fingerprinting.
"""

from __future__ import annotations

from .base import BaseDerivedObservable, DerivedCalculationCallable
from .basket import derive_basket_value
from .conversion import derive_by_transformation
from .custom import register_custom_observable, register_expression_observable
from .degree_days import derive_cdd_index, derive_hdd_index
from .dependencies import (
    detect_derived_cycles,
    get_derived_dependencies,
    topological_derivation_order,
)
from .emissions_intensity import derive_emissions_intensity
from .evaluator import (
    evaluate_derived_observable,
    get_derivation_provenance,
    resolve_derived_inputs,
)
from .expression import (
    DeclarativeExpression,
    ExpressionValidationResult,
    evaluate_declarative_expression,
    extract_expression_variables,
    validate_expression,
)
from .imbalance import derive_imbalance
from .inventory_balance import derive_inventory_change
from .midpoint import derive_bid_ask_midpoint
from .production_efficiency import derive_production_efficiency
from .registry import DerivedObservableRegistry, register_derived_observable
from .spread import derive_calendar_spread, derive_clean_spark_margin
from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableDefinition,
    DerivedObservableKind,
    DerivedObservation,
    fingerprint_derivation,
)
from .validation import (
    DerivedValidationIssue,
    DerivedValidationResult,
    validate_derived_definition,
    validate_derived_graph,
    validate_derived_observation,
)
from .weighted_average import derive_weighted_average

__all__ = (
    # types, base, fingerprinting
    "DerivedObservableKind",
    "DerivedInputValue",
    "DerivedObservableDefinition",
    "DerivationProvenance",
    "DerivedObservation",
    "fingerprint_derivation",
    "BaseDerivedObservable",
    "DerivedCalculationCallable",
    # expressions, dependencies, registry, evaluator (Section 33.3)
    "ExpressionValidationResult",
    "DeclarativeExpression",
    "validate_expression",
    "extract_expression_variables",
    "evaluate_declarative_expression",
    "get_derived_dependencies",
    "detect_derived_cycles",
    "topological_derivation_order",
    "DerivedObservableRegistry",
    "register_derived_observable",
    "resolve_derived_inputs",
    "evaluate_derived_observable",
    "get_derivation_provenance",
    "register_expression_observable",
    "register_custom_observable",
    # domain builders (Section 33.1)
    "derive_bid_ask_midpoint",
    "derive_calendar_spread",
    "derive_clean_spark_margin",
    "derive_basket_value",
    "derive_weighted_average",
    "derive_hdd_index",
    "derive_cdd_index",
    "derive_inventory_change",
    "derive_imbalance",
    "derive_production_efficiency",
    "derive_emissions_intensity",
    "derive_by_transformation",
    # validation
    "DerivedValidationIssue",
    "DerivedValidationResult",
    "validate_derived_definition",
    "validate_derived_graph",
    "validate_derived_observation",
)
