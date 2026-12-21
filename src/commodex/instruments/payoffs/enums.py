"""Independent classification enumerations for contractual commodity payoffs (Section 3.3).

Every axis is represented as an independent ``StrEnum`` so payoff family,
linearity, temporal/path dependency, outcome type, evaluation mode, boundary
semantics, exercise rules, observation cadence, quantity model, and numerical
backend can be combined orthogonally without inheritance explosion.
"""

from __future__ import annotations

from enum import StrEnum

__all__ = (
    "PayoffType",
    "PayoffLinearity",
    "PayoffDependencyType",
    "PayoffOutcomeType",
    "PayoffRight",
    "EvaluationMode",
    "EvaluationStatus",
    "ExerciseTreatment",
    "BoundaryTreatment",
    "ObservationTreatment",
    "QuantityTreatment",
    "NumericalBackend",
)


class PayoffType(StrEnum):
    """Canonical payoff family classification (Section 3.3)."""

    FIXED = "fixed"
    LINEAR = "linear"
    DIFFERENTIAL = "differential"
    RATIO = "ratio"
    VANILLA = "vanilla"
    ASIAN = "asian"
    DIGITAL = "digital"
    BARRIER = "barrier"
    LOOKBACK = "lookback"
    SPREAD = "spread"
    BASKET = "basket"
    RAINBOW = "rainbow"
    EXCHANGE = "exchange"
    FORWARD_START = "forward_start"
    COMPOUND = "compound"
    CHOOSER = "chooser"
    CLIQUET = "cliquet"
    RANGE = "range"
    VARIANCE = "variance"
    VOLATILITY = "volatility"
    CORRELATION = "correlation"
    PHYSICAL = "physical"
    SWING = "swing"
    STORAGE = "storage"
    CAPACITY = "capacity"
    WEATHER = "weather"
    STRUCTURED = "structured"
    QUANTITY = "quantity"
    ENTITLEMENT = "entitlement"
    SERVICE = "service"
    CONDITIONAL = "conditional"
    PIECEWISE = "piecewise"
    COMPOSITE = "composite"
    CUSTOM = "custom"


class PayoffLinearity(StrEnum):
    """Mathematical linearity class of a contractual payoff."""

    CONSTANT = "constant"
    LINEAR = "linear"
    PIECEWISE_LINEAR = "piecewise_linear"
    NON_LINEAR = "non_linear"


class PayoffDependencyType(StrEnum):
    """Temporal and state dependency structure of a contractual payoff."""

    TERMINAL = "terminal"
    PERIODIC = "periodic"
    PATH_DEPENDENT = "path_dependent"
    STATE_DEPENDENT = "state_dependent"


class PayoffOutcomeType(StrEnum):
    """Contractual economic outcome produced when a payoff is evaluated."""

    CASH = "cash"
    QUANTITY = "quantity"
    ENTITLEMENT = "entitlement"
    POSITION_CREATION = "position_creation"
    SERVICE = "service"
    COMPOSITE = "composite"


class PayoffRight(StrEnum):
    """Option / asymmetric payoff right classification."""

    CALL = "call"
    PUT = "put"
    CUSTOM = "custom"


class EvaluationMode(StrEnum):
    """Epistemological mode under which a payoff is evaluated."""

    REALISED = "realised"
    PARTIAL = "partial"
    SCENARIO = "scenario"
    SIMULATED = "simulated"
    SYMBOLIC = "symbolic"


class EvaluationStatus(StrEnum):
    """Completion and validity status of a payoff evaluation result."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    UNRESOLVED = "unresolved"
    INVALID = "invalid"


class ExerciseTreatment(StrEnum):
    """How exercise decisions are incorporated during payoff evaluation."""

    NOT_APPLICABLE = "not_applicable"
    EXPLICIT = "explicit"
    AUTOMATIC = "automatic"
    CONDITIONAL = "conditional"


class BoundaryTreatment(StrEnum):
    """Boundary inequality semantics for strikes, barriers, caps, floors, and triggers."""

    STRICT = "strict"
    INCLUSIVE = "inclusive"


class ObservationTreatment(StrEnum):
    """Whether barrier or path monitoring is evaluated on discrete or continuous observations."""

    DISCRETE = "discrete"
    CONTINUOUS = "continuous"


class QuantityTreatment(StrEnum):
    """How contractual quantity enters a payoff calculation."""

    FIXED = "fixed"
    RATE_BASED = "rate_based"
    VARIABLE = "variable"
    CONTINGENT = "contingent"


class NumericalBackend(StrEnum):
    """Numerical execution backend for payoff evaluation."""

    DECIMAL = "decimal"
    FLOAT64 = "float64"
    ARRAY = "array"
    CUSTOM = "custom"
