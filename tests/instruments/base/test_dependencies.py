"""Tests for commodex.instruments.base.dependencies (Sections 19.1-19.4)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.core.conventions.types import ConventionReference
from commodex.instruments.base.base import CompositeInstrument, CustomInstrument
from commodex.instruments.base.context import InstrumentResolutionContext
from commodex.instruments.base.dependencies import (
    DependencyStatus,
    build_dependency_graph,
    detect_dependency_cycles,
    get_dependants,
    get_dependencies,
    get_dependency_fingerprints,
    get_direct_dependencies,
    get_incompatible_dependencies,
    get_missing_dependencies,
    get_transitive_dependencies,
    resolve_dependencies,
    topological_sort,
    validate_dependencies,
)
from commodex.instruments.base.enums import (
    DependencyType,
    InstrumentType,
    UnderlyingType,
    ValidationMode,
    ValidationSeverity,
)
from commodex.instruments.base.types import (
    CalendarReference,
    InstrumentDependency,
    InstrumentTerms,
    InstrumentVersion,
    PayoffReference,
    UnderlyingReference,
)
from commodex.instruments.lifecycle.types import LifecycleReference
from commodex.instruments.specifications.identifiers import InstrumentId
from commodex.instruments.specifications.types import SpecificationReference


class _TrackingProvider:
    """Arbitrary external provider that records every requested key to prove lazy targeted lookup."""

    provider_id = "TRACKING_EXT"

    def __init__(self, entries: dict[str, object]) -> None:
        self._entries = dict(entries)
        self.queried: list[tuple[str, str | None, date | None, UTCTimestamp | None]] = []

    def resolve(
        self,
        target_id: str,
        *,
        version: str | None = None,
        effective_date: date | None = None,
        as_of: UTCTimestamp | None = None,
        dependency_type: str | None = None,
    ) -> object | None:
        self.queried.append((target_id, version, effective_date, as_of))
        return self._entries.get(target_id)


def _make_option_on_future() -> tuple[CustomInstrument, CustomInstrument]:
    future = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:BRENT:FUT:2027Z"),
        instrument_type=InstrumentType.FUTURE,
        specification_reference=SpecificationReference("SPEC.ICE.BRENT", "2.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="brent_future",
        lifecycle_reference=LifecycleReference(lifecycle_id="LC.BRENT.2027Z", version="1.0.0"),
        terms=InstrumentTerms(
            currency="USD",
            calendar_references=(CalendarReference(calendar_id="CAL.ICE.TRADING", version="2027.1", role="trading"),),
            convention_references=(ConventionReference("CONV.SETTLE.CASH", version="1.0.0"),),
            parameters={
                "quality_reference": "GRADE.BRENT_BLENDS",
                "location_reference": "LOC.SULLOM_VOE",
            },
        ),
    )

    option = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:BRENT:OPT:2027Z:C80"),
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.ICE.BRENT.OPT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="asian_option_on_future",
        lifecycle_reference=LifecycleReference(lifecycle_id="LC.OPT.EXERCISE.2027Z", version="1.0.0"),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.BRENT.Z27",
                underlying_type=UnderlyingType.FUTURE,
                instrument_id=future.instrument_id,
                benchmark_id="BM.ICE.BRENT.SETTLE",
                metadata={"observation_id": "OBS.BRENT.DAILY_FIX"},
            ),
        ),
        dependencies=(
            InstrumentDependency(
                dependency_id="OPT:VOL_SURFACE_HINT",
                dependency_type=DependencyType.OBSERVATION.value,
                target_id="OBS.OPTIONAL.HINT",
                required=False,
                description="Optional supplementary reference",
            ),
        ),
        terms=InstrumentTerms(
            currency="EUR",
            calendar_references=(CalendarReference(calendar_id="CAL.BRENT.AVERAGING", version="2027.1", role="fixing"),),
            convention_references=(ConventionReference("CONV.OPT.EXERCISE", version="1.0.0"),),
            parameters={
                "fx_reference": "FX.EURUSD.WM",
                "payoff_reference": PayoffReference(payoff_id="PAYOFF.ASIAN_CALL", payoff_type="option", version="1.0.0").to_dict(),
            },
        ),
    )
    return future, option


def test_section_19_1_to_19_3_all_eleven_categories_graph_topo_sort_and_dependants() -> None:
    future, option = _make_option_on_future()

    put_option = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:BRENT:OPT:2027Z:P65"),
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.ICE.BRENT.OPT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="asian_put_on_future",
        terms=InstrumentTerms(currency="EUR"),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.BRENT.Z27",
                underlying_type=UnderlyingType.FUTURE,
                instrument_id=future.instrument_id,
            ),
        ),
    )

    # Nested composite containing call + put options (collar) referencing future
    composite = CompositeInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:COMP:COLLAR"),
        instrument_type=InstrumentType.STRUCTURED,
        specification_reference=SpecificationReference("SPEC.COLLAR", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        terms=InstrumentTerms(currency="EUR"),
        components=(option, put_option),
    )

    inst_provider = _TrackingProvider(
        {
            str(future.instrument_id): future,
            "UNRELATED_INSTRUMENT_999": "SHOULD_NEVER_BE_TOUCHED",
        }
    )

    direct_opt = get_direct_dependencies(option)
    trans_comp = get_transitive_dependencies(composite, providers={DependencyType.INSTRUMENT: inst_provider})

    # All 11 Section 19.1 dependency categories present across the option+future hierarchy!
    found_types = {DependencyType(d.dependency_type) for d in trans_comp}
    expected_11 = {
        DependencyType.INSTRUMENT,
        DependencyType.SPECIFICATION,
        DependencyType.CALENDAR,
        DependencyType.CONVENTION,
        DependencyType.BENCHMARK,
        DependencyType.FX,
        DependencyType.QUALITY,
        DependencyType.LOCATION,
        DependencyType.OBSERVATION,
        DependencyType.PAYOFF,
        DependencyType.LIFECYCLE,
    }
    assert expected_11 <= found_types

    # Filtering by required_only and dependency_types
    req_only = get_dependencies(option, transitive=False, required_only=True)
    assert all(d.required for d in req_only)
    assert any(not d.required and d.target_id == "OBS.OPTIONAL.HINT" for d in direct_opt)
    cal_only = get_dependencies(composite, dependency_types=[DependencyType.CALENDAR], providers={DependencyType.INSTRUMENT: inst_provider})
    assert {c.target_id for c in cal_only} == {"CAL.ICE.TRADING", "CAL.BRENT.AVERAGING"}

    # Lazy lookup proof: unrelated entries were NEVER queried
    queried_ids = {q[0] for q in inst_provider.queried}
    assert "UNRELATED_INSTRUMENT_999" not in queried_ids

    # Build graph + topological sort (upstream dependencies strictly before dependants)
    graph = build_dependency_graph(composite, providers={DependencyType.INSTRUMENT: inst_provider})
    assert not graph.has_cycles
    assert detect_dependency_cycles(graph) == ()

    topo = topological_sort(graph)
    pos = {nid: i for i, nid in enumerate(topo)}
    assert pos["calendar:CAL.ICE.TRADING"] < pos[f"instrument:{future.instrument_id}"]
    assert pos[f"instrument:{future.instrument_id}"] < pos[f"instrument:{option.instrument_id}"]
    assert pos[f"instrument:{option.instrument_id}"] < pos[f"instrument:{composite.instrument_id}"]

    # Reverse lookup via get_dependants (direct vs transitive)
    direct_cal_deps = get_dependants("CAL.ICE.TRADING", graph, dependency_type=DependencyType.CALENDAR, transitive=False)
    assert direct_cal_deps == (f"instrument:{future.instrument_id}",)
    trans_cal_deps = get_dependants("CAL.ICE.TRADING", graph, dependency_type=DependencyType.CALENDAR, transitive=True)
    assert set(trans_cal_deps) == {
        f"instrument:{future.instrument_id}",
        f"instrument:{option.instrument_id}",
        f"instrument:{put_option.instrument_id}",
        f"instrument:{composite.instrument_id}",
    }


def test_section_19_4_circular_composition_detection_and_rejection() -> None:
    inst_a = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:CYCLE:A"),
        instrument_type=InstrumentType.STRUCTURED,
        specification_reference=SpecificationReference("SPEC.CYC", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="cyclic_a",
        terms=InstrumentTerms(currency="USD"),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.B",
                underlying_type=UnderlyingType.OPTION,
                instrument_id=InstrumentId("COMMODEX:INST:CYCLE:B"),
            ),
        ),
    )
    inst_b = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:CYCLE:B"),
        instrument_type=InstrumentType.STRUCTURED,
        specification_reference=SpecificationReference("SPEC.CYC", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="cyclic_b",
        terms=InstrumentTerms(currency="USD"),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.A",
                underlying_type=UnderlyingType.OPTION,
                instrument_id=InstrumentId("COMMODEX:INST:CYCLE:A"),
            ),
        ),
    )
    prov = _TrackingProvider({str(inst_a.instrument_id): inst_a, str(inst_b.instrument_id): inst_b})

    cycles = detect_dependency_cycles(inst_a, providers={DependencyType.INSTRUMENT: prov})
    assert len(cycles) == 1
    assert cycles[0] == (
        f"instrument:{inst_a.instrument_id}",
        f"instrument:{inst_b.instrument_id}",
        f"instrument:{inst_a.instrument_id}",
    )

    with pytest.raises(ValueError, match="cyclic dependency graph"):
        topological_sort(inst_a, providers={DependencyType.INSTRUMENT: prov})

    # Even in STRUCTURAL draft mode, circular compositions are rejected as ERROR
    val = validate_dependencies(inst_a, mode=ValidationMode.STRUCTURAL, providers={DependencyType.INSTRUMENT: prov})
    assert not val.is_valid
    assert any(i.code == "CIRCULAR_DEPENDENCY" for i in val.issues)


def test_section_19_4_draft_vs_complete_validation_effective_dates_incompatibilities_and_fingerprints() -> None:
    future, option = _make_option_on_future()

    # 1. Draft construction (STRUCTURAL) permits unresolved external references
    draft_res = validate_dependencies(option, mode=ValidationMode.STRUCTURAL)
    assert draft_res.is_valid
    assert any(i.code == "UNRESOLVED_DRAFT_DEPENDENCY" for i in draft_res.issues)

    # 2. Complete validation rejects unresolved mandatory dependencies with explicit diagnostics
    complete_missing = validate_dependencies(option, mode=ValidationMode.COMPLETE)
    assert not complete_missing.is_valid
    assert any(i.code == "MISSING_REQUIRED_DEPENDENCY" for i in complete_missing.issues)

    missing_req = get_missing_dependencies(option, required_only=True)
    assert len(missing_req) >= 5
    assert all("Missing required" in m.diagnostic for m in missing_req)

    # 3. Effective-dated & historical resolution + version/date incompatibility detection
    eff = date(2027, 6, 15)
    as_of = UTCTimestamp(datetime(2027, 6, 15, 16, 0, tzinfo=timezone.utc))
    all_entries = {
        str(future.instrument_id): future,
        "SPEC.ICE.BRENT": {"version": "2.0.0", "effective_from": "2026-01-01"},
        "SPEC.ICE.BRENT.OPT": {"version": "1.0.0", "effective_from": "2026-01-01"},
        "CAL.ICE.TRADING": {"version": "2027.1", "effective_from": "2027-01-01", "effective_to": "2027-12-31"},
        "CAL.BRENT.AVERAGING": {"version": "2027.1", "effective_from": "2027-01-01", "effective_to": "2027-12-31"},
        "CONV.SETTLE.CASH": {"version": "1.0.0"},
        "CONV.OPT.EXERCISE": {"version": "1.0.0"},
        "LC.BRENT.2027Z": {"version": "1.0.0"},
        "LC.OPT.EXERCISE.2027Z": {"version": "1.0.0"},
        "BM.ICE.BRENT.SETTLE": {"provider": "ICE"},
        "OBS.BRENT.DAILY_FIX": {"unit": "USD/bbl"},
        "FX.EURUSD.WM": {"pair": "EUR/USD"},
        "GRADE.BRENT_BLENDS": {"api": "38.3"},
        "LOC.SULLOM_VOE": {"country": "GB"},
        "PAYOFF.ASIAN_CALL": {"version": "1.0.0"},
        # Note: optional OBS.OPTIONAL.HINT intentionally omitted!
    }
    ext_provider = _TrackingProvider(all_entries)
    ctx = InstrumentResolutionContext(
        effective_date=eff,
        as_of=as_of,
        specification_resolver=ext_provider,
        calendar_resolver=ext_provider,
        convention_resolver=ext_provider,
        instrument_resolver=ext_provider,
    )

    # Complete validation PASSES even though optional OBS.OPTIONAL.HINT is missing (warning only!)
    complete_ok = validate_dependencies(option, mode=ValidationMode.COMPLETE, context=ctx, providers={"*": ext_provider})
    assert complete_ok.is_valid
    assert any(
        i.code == "MISSING_OPTIONAL_DEPENDENCY" and i.severity is ValidationSeverity.WARNING
        for i in complete_ok.issues
    )

    # Deterministic SHA-256 fingerprints
    fps1 = get_dependency_fingerprints(option, context=ctx, providers={"*": ext_provider})
    fps2 = get_dependency_fingerprints(option, context=ctx, providers={"*": ext_provider})
    assert fps1 == fps2
    assert len(fps1["specification:SPEC.ICE.BRENT.OPT"]) == 64

    # Now inject a version mismatch & expired calendar -> caught by get_incompatible_dependencies & COMPLETE validation
    bad_entries = dict(all_entries)
    bad_entries["SPEC.ICE.BRENT.OPT"] = {"version": "9.9.9"}  # Expected 1.0.0
    bad_entries["CAL.BRENT.AVERAGING"] = {"version": "2027.1", "effective_from": "2025-01-01", "effective_to": "2026-12-31"}
    bad_provider = _TrackingProvider(bad_entries)

    incompats = get_incompatible_dependencies(option, context=ctx, providers={"*": bad_provider})
    assert len(incompats) == 2
    assert all(ic.status == DependencyStatus.INCOMPATIBLE for ic in incompats)
    assert any("Pinned version mismatch" in ic.diagnostic for ic in incompats)
    assert any("expired before" in ic.diagnostic for ic in incompats)

    with pytest.raises(ValueError, match="Unresolved or incompatible mandatory dependencies"):
        resolve_dependencies(option, context=ctx, providers={"*": bad_provider}, allow_unresolved=False)
