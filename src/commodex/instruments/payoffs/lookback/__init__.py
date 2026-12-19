"""Lookback commodity option payoffs with partial-window extrema, revisions, and discrete/continuous monitoring (Section 12)."""

from __future__ import annotations

from .base import BaseLookbackPayoff
from .continuous import evaluate_continuous_lookback_extrema
from .discrete import evaluate_discrete_lookback_extrema
from .fixed_strike_call import FixedStrikeLookbackCallPayoff
from .fixed_strike_put import FixedStrikeLookbackPutPayoff
from .floating_strike_call import FloatingStrikeLookbackCallPayoff
from .floating_strike_put import FloatingStrikeLookbackPutPayoff
from .historical_extrema import (
    ExternalExtremaAttestation,
    LookbackObservation,
    LookbackRevisionPolicy,
    RealisedExtrema,
    coerce_lookback_observations,
    compute_realised_extrema,
    resolve_historical_observations,
)
from .maximum import compute_lookback_maximum, running_maximum
from .minimum import compute_lookback_minimum, running_minimum
from .multi_window import MultiWindowLookbackPayoff
from .partial_window import (
    PartialLookbackDecomposition,
    PartialWindowLookbackPayoff,
    decompose_partial_lookback,
)
from .validation import (
    LookbackValidationIssue,
    LookbackValidationReport,
    validate_lookback_payoff,
)

__all__ = (
    # Historical extrema & revisions
    "LookbackRevisionPolicy",
    "LookbackObservation",
    "ExternalExtremaAttestation",
    "RealisedExtrema",
    "coerce_lookback_observations",
    "resolve_historical_observations",
    "compute_realised_extrema",
    "compute_lookback_maximum",
    "running_maximum",
    "compute_lookback_minimum",
    "running_minimum",
    # Monitoring engines
    "evaluate_discrete_lookback_extrema",
    "evaluate_continuous_lookback_extrema",
    # Base & 4 canonical lookback payoffs
    "BaseLookbackPayoff",
    "FixedStrikeLookbackCallPayoff",
    "FixedStrikeLookbackPutPayoff",
    "FloatingStrikeLookbackCallPayoff",
    "FloatingStrikeLookbackPutPayoff",
    # Partial & multi-window lookbacks
    "PartialLookbackDecomposition",
    "decompose_partial_lookback",
    "PartialWindowLookbackPayoff",
    "MultiWindowLookbackPayoff",
    # Validation
    "LookbackValidationIssue",
    "LookbackValidationReport",
    "validate_lookback_payoff",
)
