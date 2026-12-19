"""Tests for observables identifiers.py, references.py, and classification.py (Sections 5.1-5.3)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.base.enums import ReferencePolicy
from commodex.instruments.base.references import GradeReference, LocationReference
from commodex.instruments.observables.classification import (
    ObservableClassificationCriteria,
    ObservableDomain,
    classify_observable,
    matches_observable_classification,
)
from commodex.instruments.observables.enums import (
    ObservableType,
    ObservationAvailability,
    ObservationFrequency,
    ObservationOrigin,
    ObservationPerspective,
    ObservationPrecision,
    ObservationQualityStatus,
    ObservationStatus,
    ObservationValueType,
)
from commodex.instruments.observables.identifiers import (
    IdentityDimension,
    ObservableAliasRegistry,
    create_observable_id,
    create_observation_id,
    detect_identifier_collision,
    normalise_observable_id,
    parse_observable_id,
    register_external_identifier,
    register_observable_alias,
    resolve_external_identifier,
    resolve_observable_alias,
    validate_observable_id,
    validate_observation_key,
)
from commodex.instruments.observables.references import (
    compare_observable_references,
    pin_observable_reference,
    resolve_observable_reference,
    validate_observable_reference,
)
from commodex.instruments.observables.types import (
    CommodityReference,
    ObservableDefinition,
    ObservableId,
    ObservableReference,
    Observation,
    ObservationContext,
    ObservationKey,
    ObservationMetadata,
    ObservationProvenance,
    ObservationQuality,
    ObservationValue,
)


def test_section_5_1_and_5_2_structured_and_opaque_identifiers_and_dimensions() -> None:
    # All 13 Section 5.2 identity dimensions
    assert {d.value for d in IdentityDimension} == {
        "commodity",
        "instrument",
        "product",
        "location",
        "grade",
        "price_type",
        "tenor",
        "methodology",
        "delivery_period",
        "measurement_basis",
        "provider_namespace",
        "observation_interval",
        "revision",
    }

    # All 6 illustrative synthetic namespaces parse and validate cleanly
    examples = (
        ("PRICE.FUTURE.EXAMPLE.CRUDE.2027Z.SETTLEMENT", ObservableType.PRICE),
        ("BENCHMARK.EXAMPLE.NATURAL_GAS.HUB_A.DAY_AHEAD", ObservableType.BENCHMARK),
        ("FLOW.GAS.PIPELINE_A.ENTRY.METERED", ObservableType.FLOW),
        ("QUALITY.CRUDE.GRADE_A.SULPHUR", ObservableType.QUALITY),
        ("WEATHER.STATION_A.TEMPERATURE.DAILY_MEAN", ObservableType.WEATHER),
        ("INVENTORY.GAS.FACILITY_A.WORKING_GAS", ObservableType.INVENTORY),
    )
    for raw_id, expected_type in examples:
        assert validate_observable_id(raw_id).is_valid
        parsed = parse_observable_id(raw_id)
        assert parsed.is_opaque is False
        assert parsed.observable_type is expected_type

    # Opaque canonical ID with structured metadata is equally valid
    opaque = create_observable_id(opaque_id="OBS_8F3A19B2")
    assert validate_observable_id(opaque).is_valid
    parsed_opaque = parse_observable_id(opaque, metadata={"commodity": "CRUDE_OIL", "location": "HUB_A"})
    assert parsed_opaque.is_opaque is True
    assert parsed_opaque.dimensions["commodity"] == "CRUDE_OIL"

    # Normalisation & validation guards
    assert normalise_observable_id("  price.future.crude.2027z  ") == ObservableId("PRICE.FUTURE.CRUDE.2027Z")
    assert not validate_observable_id("PRICE..EMPTY").is_valid
    assert not validate_observable_id("PRICE WITH SPACES").is_valid

    # Observation key validation
    key = ObservationKey(observation_date=date(2027, 6, 15), dimensions={"location": "HUB_A"})
    assert validate_observation_key(key, expected_precision=ObservationPrecision.DATE, required_dimensions=("location",)).is_valid
    assert not validate_observation_key(key, expected_precision=ObservationPrecision.SECOND).is_valid
    assert not validate_observation_key(key, required_dimensions=("grade",)).is_valid

    # Deterministic SHA-256 observation IDs distinguish revisions & providers
    oid1 = create_observation_id(opaque, key, revision_id="REV1", provider_id="PROV_A")
    oid2 = create_observation_id(opaque, key, revision_id="REV1", provider_id="PROV_A")
    oid3 = create_observation_id(opaque, key, revision_id="REV2", provider_id="PROV_A")
    assert oid1 == oid2
    assert oid1 != oid3


def test_section_5_3_provider_metadata_vs_distinct_methodologies_and_aliases() -> None:
    # Provider namespace is NOT baked into economic ObservableId, whereas methodology IS!
    id_prov_a = create_observable_id(
        observable_type=ObservableType.BENCHMARK,
        dimensions={
            IdentityDimension.COMMODITY: "NATURAL_GAS",
            IdentityDimension.LOCATION: "HUB_A",
            IdentityDimension.METHODOLOGY: "METH_VWAP",
            IdentityDimension.PROVIDER_NAMESPACE: "VENDOR_ALPHA",
        },
    )
    id_prov_b = create_observable_id(
        observable_type=ObservableType.BENCHMARK,
        dimensions={
            IdentityDimension.COMMODITY: "NATURAL_GAS",
            IdentityDimension.LOCATION: "HUB_A",
            IdentityDimension.METHODOLOGY: "METH_VWAP",
            IdentityDimension.PROVIDER_NAMESPACE: "VENDOR_BETA",
        },
    )
    id_other_meth = create_observable_id(
        observable_type=ObservableType.BENCHMARK,
        dimensions={
            IdentityDimension.COMMODITY: "NATURAL_GAS",
            IdentityDimension.LOCATION: "HUB_A",
            IdentityDimension.METHODOLOGY: "METH_WINDOW_CLOSE",
        },
    )
    assert id_prov_a == id_prov_b
    assert id_prov_a != id_other_meth

    # Multiple external providers map cleanly to the SAME canonical economic observable
    reg = ObservableAliasRegistry()
    register_external_identifier("VENDOR_ALPHA", "NG_HUBA_DA", id_prov_a, registry=reg)
    register_external_identifier("VENDOR_BETA", "GAS-HUBA-1D", id_prov_a, registry=reg)
    register_observable_alias("HUB_A_GAS_BENCH", id_prov_a, registry=reg)

    assert resolve_external_identifier("VENDOR_ALPHA", "NG_HUBA_DA", registry=reg) == id_prov_a
    assert resolve_external_identifier("VENDOR_BETA", "GAS-HUBA-1D", registry=reg) == id_prov_a
    assert resolve_observable_alias("HUB_A_GAS_BENCH", registry=reg) == id_prov_a

    # Same economic observable from two different providers -> NO collision!
    def_prov_a = ObservableDefinition(
        observable_id=id_prov_a,
        observable_type=ObservableType.BENCHMARK,
        value_type=ObservationValueType.DECIMAL,
        name="Hub A Gas Benchmark (Vendor Alpha)",
        commodity_reference=CommodityReference(commodity_id="NATURAL_GAS"),
        location_reference=LocationReference(location_id="HUB_A"),
        methodology_reference="METH_VWAP",
        unit="MWh",
        currency="EUR",
        metadata=ObservationMetadata(provenance=ObservationProvenance(source_id="SRC_A", provider_id="VENDOR_ALPHA")),
    )
    def_prov_b = ObservableDefinition(
        observable_id=id_prov_a,
        observable_type=ObservableType.BENCHMARK,
        value_type=ObservationValueType.DECIMAL,
        name="Hub A Gas Benchmark (Vendor Beta)",
        commodity_reference=CommodityReference(commodity_id="NATURAL_GAS"),
        location_reference=LocationReference(location_id="HUB_A"),
        methodology_reference="METH_VWAP",
        unit="MWh",
        currency="EUR",
        metadata=ObservationMetadata(provenance=ObservationProvenance(source_id="SRC_B", provider_id="VENDOR_BETA")),
    )
    assert detect_identifier_collision((def_prov_a, def_prov_b)) == ()

    # Different benchmark methodology sharing the SAME observable_id -> METHODOLOGY_COLLISION!
    def_wrong_meth = ObservableDefinition(
        observable_id=id_prov_a,
        observable_type=ObservableType.BENCHMARK,
        value_type=ObservationValueType.DECIMAL,
        name="Hub A Gas Different Methodology",
        commodity_reference=CommodityReference(commodity_id="NATURAL_GAS"),
        location_reference=LocationReference(location_id="HUB_A"),
        methodology_reference="METH_WINDOW_CLOSE",
        unit="MWh",
        currency="EUR",
    )
    collisions = detect_identifier_collision((def_prov_a, def_wrong_meth))
    assert len(collisions) == 1
    assert collisions[0].collision_type == "methodology_collision"


def test_section_5_3_reference_resolution_and_multidimensional_classification() -> None:
    canon_id = ObservableId("BENCHMARK.EXAMPLE.NATURAL_GAS.HUB_A.DAY_AHEAD")
    reg = ObservableAliasRegistry()
    register_external_identifier("PRA_ONE", "GAS.DA.HUBA", canon_id, registry=reg)
    register_observable_alias("HUBA_DA", canon_id, registry=reg)

    v1 = ObservableDefinition(
        observable_id=canon_id,
        observable_type=ObservableType.BENCHMARK,
        value_type=ObservationValueType.DECIMAL,
        name="Hub A Day-Ahead v1",
        commodity_reference=CommodityReference(commodity_id="NATURAL_GAS"),
        location_reference=LocationReference(location_id="HUB_A"),
        observation_frequency=ObservationFrequency.DAILY,
        methodology_reference="METH_V1",
        unit="MWh",
        currency="EUR",
        version="1.0.0",
        effective_period=EffectivePeriod(start=date(2025, 1, 1), end=date(2026, 12, 31)),
    )
    v2 = ObservableDefinition(
        observable_id=canon_id,
        observable_type=ObservableType.BENCHMARK,
        value_type=ObservationValueType.DECIMAL,
        name="Hub A Day-Ahead v2",
        commodity_reference=CommodityReference(commodity_id="NATURAL_GAS"),
        location_reference=LocationReference(location_id="HUB_A"),
        observation_frequency=ObservationFrequency.DAILY,
        methodology_reference="METH_V2",
        unit="MWh",
        currency="EUR",
        version="2.0.0",
        effective_period=EffectivePeriod(start=date(2027, 1, 1), end=date(2028, 12, 31)),
    )

    # Resolve via external provider symbol with effective date in 2026 -> v1; in 2027 -> v2
    ext_ref = ObservableReference(observable_id="GAS.DA.HUBA", provider_id="PRA_ONE")
    assert validate_observable_reference(ext_ref)[0] is True

    res_2026 = resolve_observable_reference(
        ext_ref,
        definitions=(v1, v2),
        alias_registry=reg,
        context=ObservationContext(effective_date=date(2026, 6, 1)),
    )
    assert res_2026.canonical_id == canon_id
    assert res_2026.resolved_via == "external_provider"
    assert res_2026.definition == v1

    res_2027 = resolve_observable_reference(
        "HUBA_DA",
        definitions=(v1, v2),
        alias_registry=reg,
        context=ObservationContext(effective_date=date(2027, 6, 1)),
    )
    assert res_2027.resolved_via == "alias"
    assert res_2027.definition == v2

    # Pinned resolution selects exact version regardless of newer version
    pinned = pin_observable_reference(ObservableReference(observable_id=canon_id), "1.0.0")
    res_pinned = resolve_observable_reference(pinned, definitions=(v1, v2), policy=ReferencePolicy.PINNED)
    assert res_pinned.definition == v1

    # Compare references across alias and canonical ID
    cmp = compare_observable_references("HUBA_DA", ext_ref, alias_registry=reg)
    assert cmp.same_observable is True

    # Multi-dimensional classification on ObservableDefinition and Observation
    prof_def = classify_observable(v2)
    assert prof_def.observable_type is ObservableType.BENCHMARK
    assert prof_def.domain is ObservableDomain.MARKET
    assert prof_def.is_benchmark is True
    assert prof_def.commodity_id == "NATURAL_GAS"
    assert prof_def.location_id == "HUB_A"

    assert matches_observable_classification(
        v2,
        ObservableClassificationCriteria(
            observable_type=(ObservableType.BENCHMARK, ObservableType.PRICE),
            domain=ObservableDomain.MARKET,
            commodity_id="NATURAL_GAS",
            currency="eur",
            is_benchmark=True,
        ),
    )
    assert not matches_observable_classification(v2, {"domain": ObservableDomain.PHYSICAL})

    # Observation record preserves all independent axes in classification
    obs = Observation(
        observation_id="OBS.1",
        observable_reference=ObservableReference(observable_id="QUALITY.CRUDE.GRADE_A.SULPHUR", unit="pct"),
        observation_key=ObservationKey(observation_date=date(2027, 6, 15)),
        value=ObservationValue(value_type=ObservationValueType.DECIMAL, value=Decimal("0.42"), unit="pct"),
        status=ObservationStatus.PRELIMINARY,
        availability=ObservationAvailability.AVAILABLE,
        origin=ObservationOrigin.ASSESSED,
        perspective=ObservationPerspective.REALISED,
        quality=ObservationQuality(status=ObservationQualityStatus.VALID),
    )
    prof_obs = classify_observable(obs)
    assert prof_obs.observable_type is ObservableType.QUALITY
    assert prof_obs.domain is ObservableDomain.PHYSICAL
    assert prof_obs.is_physical_measurement is True
    assert prof_obs.status is ObservationStatus.PRELIMINARY
    assert prof_obs.availability is ObservationAvailability.AVAILABLE
    assert prof_obs.origin is ObservationOrigin.ASSESSED
    assert prof_obs.quality_status is ObservationQualityStatus.VALID
    assert matches_observable_classification(
        obs,
        {"domain": "physical", "status": "preliminary", "quality_status": "valid", "origin": "assessed"},
    )
