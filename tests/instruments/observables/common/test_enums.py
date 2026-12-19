from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import StrEnum

import pytest

from commodex.instruments.observables import enums, types


@pytest.mark.parametrize("name", enums.__all__)
def test_wire_values(name):
    cls = getattr(enums, name)
    assert issubclass(cls, StrEnum)
    for item in cls:
        assert cls(item.name.lower()) is item


def test_publication_status_is_independent():
    record = types.Observation(
        observation_id="first",
        observable_reference=types.ObservableReference(observable_id="hub"),
        observation_key=types.ObservationKey(observation_date=date(2027, 1, 15)),
        value=types.ObservationValue(value_type="decimal", value=Decimal("75.20")),
        status="preliminary", availability="available", origin="assessed",
        perspective="realised", quality=types.ObservationQuality(status="valid"),
    )
    correction = replace(
        record, observation_id="second", supersedes_id=record.observation_id,
        status="corrected", value=replace(record.value, value=Decimal("75.21")),
    )
    assert record.status is enums.ObservationStatus.PRELIMINARY
    assert correction.status is enums.ObservationStatus.CORRECTED
    for item in (record, correction):
        assert item.availability is enums.ObservationAvailability.AVAILABLE
        assert item.origin is enums.ObservationOrigin.ASSESSED
        assert item.quality.status is enums.ObservationQualityStatus.VALID
        assert item.perspective is enums.ObservationPerspective.REALISED
    withheld = replace(record, availability="withheld", value=None, status="final")
    assert withheld.status is enums.ObservationStatus.FINAL
    assert withheld.availability is enums.ObservationAvailability.WITHHELD
    missing = replace(record, status="missing", value=None)
    assert missing.availability is enums.ObservationAvailability.MISSING
    assert missing.status is None
    with pytest.raises(ValueError):
        replace(record, availability="missing")
    with pytest.raises(ValueError):
        enums.ObservationStatus("available")


def test_quality_compatibility():
    assert types.ObservationQuality(is_valid=False).status is enums.ObservationQualityStatus.INVALID
    assert types.ObservationQuality().status is enums.ObservationQualityStatus.UNKNOWN
    suspect = types.ObservationQuality(status="suspect")
    assert suspect.is_valid is None
    assert replace(suspect, status="valid").is_valid is True
    with pytest.raises(ValueError):
        types.ObservationQuality(status="suspect", is_valid=True)


def test_shared_classifications_and_legacy_values():
    assert types.ObservableType is enums.ObservableType
    assert types.ObservationStatus is enums.ObservationStatus
    assert types.ObservationFrequency is enums.ObservationFrequency
    assert types.ObservationValueType is enums.ObservationValueType
    category = types.ObservationValue(value_type="categorical", value="A")
    record = types.ObservationValue(value_type="structured_record", value={"grade": category})
    assert record.value_type is enums.ObservationValueType.RECORD
    assert record.value["grade"].value_type is enums.ObservationValueType.CATEGORY
    assert enums.ObservableType("fx") is enums.ObservableType.FX_RATE
    assert enums.ObservableType("operation") is enums.ObservableType.OPERATIONAL
    ctx = types.ObservationContext(revision_policy="first_published")
    assert ctx.revision_policy is enums.RevisionPolicy.FIRST_PUBLISHED


def test_section_4_1_and_4_2_complete_coverage_and_dimension_independence():
    # Section 4.1: all 24 specified ObservableType families
    expected_families = {
        "price", "benchmark", "market_quote", "index", "spread",
        "interest_rate", "fx_rate", "volatility", "return", "correlation",
        "quantity", "flow", "quality", "production", "inventory",
        "capacity", "logistics", "operational", "weather", "environmental",
        "entitlement", "event", "derived", "custom",
    }
    assert expected_families <= {m.value for m in enums.ObservableType}

    # Section 4.2: all 13 classification enumerations and every specified value
    expected_4_2 = {
        enums.ObservationValueType: {
            "decimal", "integer", "boolean", "category", "quantity", "range", "vector", "record",
        },
        enums.ObservationFrequency: {
            "tick", "secondly", "minutely", "hourly", "daily", "weekly",
            "monthly", "quarterly", "annual", "irregular", "event_driven",
        },
        enums.ObservationStatus: {"preliminary", "provisional", "final", "corrected", "withdrawn"},
        enums.ObservationOrigin: {
            "observed", "assessed", "calculated", "estimated", "forecast", "simulated", "synthetic",
        },
        enums.ObservationQualityStatus: {"valid", "suspect", "invalid", "unknown"},
        enums.ObservationAvailability: {"available", "pending", "missing", "withheld", "unavailable"},
        enums.ObservationPrecision: {"date", "second", "millisecond", "microsecond", "nanosecond", "interval"},
        enums.RevisionPolicy: {"first_published", "latest_available", "final_only", "pinned_revision"},
        enums.SamplingMethod: {"point", "first", "last", "mean", "sum", "minimum", "maximum", "ohlc"},
        enums.AlignmentPolicy: {"exact", "previous", "next", "nearest", "interval_overlap"},
        enums.MissingObservationPolicy: {
            "error", "defer", "skip", "substitute", "interpolate", "forward_fill",
        },
        enums.AggregationMethod: {
            "arithmetic", "geometric", "weighted", "sum", "minimum", "maximum", "median", "custom",
        },
        enums.ObservationPerspective: {"realised", "projected", "contractual", "scenario"},
    }
    for enum_cls, required_values in expected_4_2.items():
        actual = {m.value for m in enum_cls}
        assert required_values <= actual, f"Missing values in {enum_cls.__name__}: {required_values - actual}"

    # All 14 enumerations are shared identically between observables.enums and observables.types
    for name in enums.__all__:
        assert getattr(types, name) is getattr(enums, name)

    # Independent record dimensions must NOT conflate values across axes
    independent_axes = (
        enums.ObservationStatus,
        enums.ObservationAvailability,
        enums.ObservationOrigin,
        enums.ObservationQualityStatus,
        enums.ObservationPerspective,
    )
    for i, axis_a in enumerate(independent_axes):
        vals_a = {m.value for m in axis_a}
        for axis_b in independent_axes[i + 1:]:
            vals_b = {m.value for m in axis_b}
            assert vals_a.isdisjoint(vals_b), f"Conflated values between {axis_a.__name__} and {axis_b.__name__}"


def test_precision_and_context_policy_enum_wiring():
    # ObservationKey precision inference & strict validation
    date_key = types.ObservationKey(observation_date=date(2027, 6, 15))
    assert date_key.precision is enums.ObservationPrecision.DATE

    win_key = types.ObservationKey(window=types.ObservationWindow(start=date(2027, 6, 1), end=date(2027, 7, 1)))
    assert win_key.precision is enums.ObservationPrecision.INTERVAL

    sec_key = types.ObservationKey(instant=datetime(2027, 6, 15, 12, 0, 0, tzinfo=timezone.utc))
    assert sec_key.precision is enums.ObservationPrecision.SECOND

    ns_key = types.ObservationKey(
        instant=datetime(2027, 6, 15, 12, 0, 0, 123456, tzinfo=timezone.utc),
        precision="nanosecond",
    )
    assert ns_key.precision is enums.ObservationPrecision.NANOSECOND

    with pytest.raises(ValueError, match="DATE precision"):
        types.ObservationKey(observation_date=date(2027, 6, 15), precision="second")
    with pytest.raises(ValueError, match="INTERVAL precision"):
        types.ObservationKey(
            window=types.ObservationWindow(start=date(2027, 6, 1), end=date(2027, 7, 1)),
            precision="date",
        )
    with pytest.raises(ValueError, match="Instant observation keys"):
        types.ObservationKey(instant=datetime(2027, 6, 15, 12, 0, tzinfo=timezone.utc), precision="date")

    # ObservationContext wires all policy and perspective enums
    ctx = types.ObservationContext(
        revision_policy="final_only",
        alignment_policy="interval_overlap",
        missing_observation_policy="defer",
        sampling_method="ohlc",
        aggregation_method="weighted",
        perspective="contractual",
    )
    assert ctx.revision_policy is enums.RevisionPolicy.FINAL_ONLY
    assert ctx.alignment_policy is enums.AlignmentPolicy.INTERVAL_OVERLAP
    assert ctx.missing_observation_policy is enums.MissingObservationPolicy.DEFER
    assert ctx.sampling_method is enums.SamplingMethod.OHLC
    assert ctx.aggregation_method is enums.AggregationMethod.WEIGHTED
    assert ctx.perspective is enums.ObservationPerspective.CONTRACTUAL
