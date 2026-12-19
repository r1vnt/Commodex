"""Foreign exchange observables package (Section 13).

Reuses Core Units currency parsing and FXFixing/FXRateSet interoperability while
enforcing explicit base/quote orientation, positive rates, exact bid/ask inversion,
timestamp-compatible cross/triangulation provenance, strict historical-fixing
enforcement, and separation of fixed contractual FX terms from live observations.
"""

from __future__ import annotations

from .base import BaseFXObservable, FXObservationRegistry, FXProviderProtocol
from .bid_ask import convert_at_fx_side, create_fx_bid_ask, is_crossed_fx_quote
from .contractual_fx import create_contractual_fx_rate, ensure_live_fx_observation
from .cross import derive_cross_rate
from .currency_pair import CurrencyPair, FXQuotationDirection, parse_currency_pair
from .fixing import (
    FXFixing,
    FXRateSet,
    create_fx_fixing,
    from_core_fx_fixing,
    to_core_fx_fixing,
    to_core_fx_rate_set,
)
from .forward import create_forward_fx, derive_forward_from_spot_and_points
from .forward_points import create_forward_points, derive_forward_points
from .historical import ensure_historical_fx_fixing, resolve_historical_fx_fixing
from .inverse import invert_fx_bid_ask, invert_fx_observation
from .midpoint import compute_fx_midpoint
from .spot import create_spot_fx
from .triangulation import triangulate_fx_rate
from .types import (
    ContractualFXRate,
    FXBidAskQuote,
    FXForwardPointsObservation,
    FXObservation,
    FXOriginKind,
    FXProvenance,
    FXRateType,
)
from .validation import (
    FXValidationIssue,
    FXValidationResult,
    validate_fx_bid_ask,
    validate_fx_observation,
    validate_triangulation_compatibility,
)

__all__ = (
    # Core types, pairs & enums
    "FXQuotationDirection",
    "CurrencyPair",
    "parse_currency_pair",
    "FXRateType",
    "FXOriginKind",
    "FXProvenance",
    "FXObservation",
    "FXBidAskQuote",
    "FXForwardPointsObservation",
    "ContractualFXRate",
    "FXFixing",
    "FXRateSet",
    "FXValidationIssue",
    "FXValidationResult",
    # External provider socket & registry
    "BaseFXObservable",
    "FXProviderProtocol",
    "FXObservationRegistry",
    # Spot, forward, fixing & forward points
    "create_spot_fx",
    "create_forward_fx",
    "derive_forward_from_spot_and_points",
    "create_forward_points",
    "derive_forward_points",
    "create_fx_fixing",
    "from_core_fx_fixing",
    "to_core_fx_fixing",
    "to_core_fx_rate_set",
    # Bid/ask, midpoint, inverse, cross & triangulation
    "create_fx_bid_ask",
    "is_crossed_fx_quote",
    "convert_at_fx_side",
    "compute_fx_midpoint",
    "invert_fx_observation",
    "invert_fx_bid_ask",
    "derive_cross_rate",
    "triangulate_fx_rate",
    # Historical & contractual FX guards
    "resolve_historical_fx_fixing",
    "ensure_historical_fx_fixing",
    "create_contractual_fx_rate",
    "ensure_live_fx_observation",
    # Validation
    "validate_fx_observation",
    "validate_fx_bid_ask",
    "validate_triangulation_compatibility",
)
