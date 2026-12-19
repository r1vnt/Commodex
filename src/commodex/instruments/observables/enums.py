"""Independent classifications for observable definitions, records, and processing policies (Section 4).

Each classification axis is modelled as an independent ``StrEnum`` rather than
collapsing publication lifecycle, availability, provenance origin, data quality,
and perspective into a single status enumeration. For example, a ``PRELIMINARY``
observation can simultaneously be ``AVAILABLE``, ``VALID``, externally
``ASSESSED``, ``REALISED``, and later superseded by a ``CORRECTED`` revision.
"""

from __future__ import annotations

from enum import StrEnum

__all__ = (
    "ObservableType",
    "ObservationValueType",
    "ObservationFrequency",
    "ObservationStatus",
    "ObservationOrigin",
    "ObservationQualityStatus",
    "ObservationAvailability",
    "ObservationPrecision",
    "RevisionPolicy",
    "SamplingMethod",
    "AlignmentPolicy",
    "MissingObservationPolicy",
    "AggregationMethod",
    "ObservationPerspective",
)


class ObservableType(StrEnum):
    """Domain family of a reusable observable definition (Section 4.1)."""

    PRICE = "price"
    BENCHMARK = "benchmark"
    MARKET_QUOTE = "market_quote"
    INDEX = "index"
    SPREAD = "spread"
    INTEREST_RATE = "interest_rate"
    FX_RATE = "fx_rate"
    VOLATILITY = "volatility"
    RETURN = "return"
    CORRELATION = "correlation"
    QUANTITY = "quantity"
    FLOW = "flow"
    QUALITY = "quality"
    PRODUCTION = "production"
    INVENTORY = "inventory"
    CAPACITY = "capacity"
    LOGISTICS = "logistics"
    OPERATIONAL = "operational"
    WEATHER = "weather"
    ENVIRONMENTAL = "environmental"
    ENTITLEMENT = "entitlement"
    EVENT = "event"
    DERIVED = "derived"
    CUSTOM = "custom"
    SETTLEMENT_PRICE = "settlement_price"
    RATE = "rate"

    # Earlier types.py aliases and wire spellings.
    FX = FX_RATE
    OPERATION = OPERATIONAL

    @classmethod
    def _missing_(cls, value: object) -> ObservableType | None:
        if isinstance(value, str):
            return {"fx": cls.FX_RATE, "operation": cls.OPERATIONAL}.get(value)
        return None


class ObservationValueType(StrEnum):
    """Structural payload type carried by an :class:`ObservationValue` (Section 4.2)."""

    DECIMAL = "decimal"
    INTEGER = "integer"
    BOOLEAN = "boolean"
    CATEGORY = "category"
    QUANTITY = "quantity"
    MONETARY_AMOUNT = "monetary_amount"
    RATE = "rate"
    INTERVAL = "interval"
    RANGE = "range"
    COMPOSITION = "composition"
    VECTOR = "vector"
    RECORD = "record"
    TIME_SERIES = "time_series"
    EVENT_REFERENCE = "event_reference"

    # Earlier types.py aliases and wire spellings.
    CATEGORICAL = CATEGORY
    STRUCTURED_RECORD = RECORD

    @classmethod
    def _missing_(cls, value: object) -> ObservationValueType | None:
        if isinstance(value, str):
            return {"categorical": cls.CATEGORY, "structured_record": cls.RECORD}.get(value)
        return None


class ObservationFrequency(StrEnum):
    """Expected temporal cadence of an observable series (Section 4.2)."""

    TICK = "tick"
    SECONDLY = "secondly"
    MINUTELY = "minutely"
    HOURLY = "hourly"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"
    IRREGULAR = "irregular"
    EVENT_DRIVEN = "event_driven"
    INTRADAY = "intraday"
    CUSTOM = "custom"


class ObservationStatus(StrEnum):
    """Publication and revision lifecycle status of an observation (independent of availability/quality)."""

    PRELIMINARY = "preliminary"
    PROVISIONAL = "provisional"
    FINAL = "final"
    CORRECTED = "corrected"
    WITHDRAWN = "withdrawn"


class ObservationOrigin(StrEnum):
    """Generation or provenance origin of an observation value (independent of status/quality)."""

    OBSERVED = "observed"
    ASSESSED = "assessed"
    CALCULATED = "calculated"
    ESTIMATED = "estimated"
    FORECAST = "forecast"
    SIMULATED = "simulated"
    SYNTHETIC = "synthetic"


class ObservationQualityStatus(StrEnum):
    """Data-quality validation assessment of an observation (independent of publication status)."""

    VALID = "valid"
    SUSPECT = "suspect"
    INVALID = "invalid"
    UNKNOWN = "unknown"


class ObservationAvailability(StrEnum):
    """Access and delivery availability state of an observation (independent of publication status)."""

    AVAILABLE = "available"
    PENDING = "pending"
    MISSING = "missing"
    WITHHELD = "withheld"
    UNAVAILABLE = "unavailable"


class ObservationPrecision(StrEnum):
    """Temporal granularity/precision of an observation key or timestamp."""

    DATE = "date"
    SECOND = "second"
    MILLISECOND = "millisecond"
    MICROSECOND = "microsecond"
    NANOSECOND = "nanosecond"
    INTERVAL = "interval"


class RevisionPolicy(StrEnum):
    """Selection rule governing how published revisions of an observation are resolved."""

    FIRST_PUBLISHED = "first_published"
    LATEST_AVAILABLE = "latest_available"
    FINAL_ONLY = "final_only"
    PINNED_REVISION = "pinned_revision"


class SamplingMethod(StrEnum):
    """Method for downsampling or extracting observations over a period or window."""

    POINT = "point"
    FIRST = "first"
    LAST = "last"
    MEAN = "mean"
    SUM = "sum"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    OHLC = "ohlc"


class AlignmentPolicy(StrEnum):
    """Temporal matching rule when aligning observations against target keys or schedules."""

    EXACT = "exact"
    PREVIOUS = "previous"
    NEXT = "next"
    NEAREST = "nearest"
    INTERVAL_OVERLAP = "interval_overlap"


class MissingObservationPolicy(StrEnum):
    """Contractual or analytical handling policy when a required observation is absent."""

    ERROR = "error"
    DEFER = "defer"
    SKIP = "skip"
    SUBSTITUTE = "substitute"
    INTERPOLATE = "interpolate"
    FORWARD_FILL = "forward_fill"


class AggregationMethod(StrEnum):
    """Method for aggregating multiple observations across an averaging or pricing window."""

    ARITHMETIC = "arithmetic"
    GEOMETRIC = "geometric"
    WEIGHTED = "weighted"
    SUM = "sum"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    MEDIAN = "median"
    CUSTOM = "custom"


class ObservationPerspective(StrEnum):
    """Analytical or contractual viewpoint of an observation record (independent of origin/status)."""

    REALISED = "realised"
    PROJECTED = "projected"
    CONTRACTUAL = "contractual"
    SCENARIO = "scenario"
