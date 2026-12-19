"""Tests for commodex.instruments.base.references (Sections 9.1 - 9.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import json

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.instruments.base.context import (
    InstrumentHistoricalContext,
    InstrumentResolutionContext,
)
from commodex.instruments.base.references import (
    BenchmarkReference,
    CalendarReference,
    CashFlowReference,
    ConventionReference,
    GradeReference,
    IndexReference,
    InstrumentReference,
    LifecycleReference,
    LocationReference,
    ObservationReference,
    PartyReference,
    PayoffReference,
    ProductReference,
    ReferencePolicy,
    SpecificationReference,
    UnderlyingReference,
    compare_references,
    detect_reference_cycle,
    get_reference_category,
    get_reference_target,
    get_reference_version,
    pin_reference,
    resolve_reference,
    resolve_reference_chain,
    unpin_reference,
    validate_reference,
)


@dataclass(frozen=True)
class _MockDef:
    target_id: str
    version: str
    published_at: UTCTimestamp | None = None


class _MockResolver:
    def __init__(self, items: dict[tuple[str, str | None], _MockDef]) -> None:
        self._items = items

    def resolve(self, ref_or_id, *, version=None, effective_date=None, as_of=None):
        if isinstance(ref_or_id, SpecificationReference):
            key = (str(ref_or_id.specification_id), str(ref_or_id.version) if ref_or_id.version else version)
        else:
            key = (str(ref_or_id), version)
        if key in self._items:
            return self._items[key]
        # Fallback to latest unpinned entry for target
        return self._items[(key[0], None)]


def test_section_9_1_all_fifteen_reference_categories_and_helpers() -> None:
    refs = (
        InstrumentReference(instrument_id="COMMODEX:INST:WTI:2027Z", version="1.0.0"),
        ProductReference(product_id="COMMODEX:PROD:WTI", version="1.0.0"),
        SpecificationReference("SPEC.WTI", "1.0.0"),
        UnderlyingReference(reference_id="UND.WTI", version="1.0.0"),
        CalendarReference(calendar_id="CAL.NYMEX", version="2027.1"),
        ConventionReference("SETT.CASH.1", "1.0.0"),
        LifecycleReference(lifecycle_id="LC.WTI.1", version="1.0.0"),
        BenchmarkReference(benchmark_id="BENCH.WTI", provider_id="pra", version="2.0.0", currency="usd"),
        IndexReference(index_id="IDX.BCOM", provider_id="bloomberg", version="3.0.0", currency="usd"),
        ObservationReference(observation_id="OBS.WTI.1", version="1.0.0"),
        PayoffReference(payoff_id="PAY.1", payoff_type="linear", version="1.0.0"),
        CashFlowReference(cashflow_id="CF.1", currency="USD"),
        LocationReference(location_id="LOC.CUSHING", location_type="hub", version="1.0.0"),
        GradeReference(grade_id="GRADE.WTI.LIGHT", commodity_id="CRUDE_OIL", version="1.0.0"),
        PartyReference(party_id="PARTY.A", role="buyer"),
    )
    assert len(refs) == 15
    categories = {get_reference_category(r) for r in refs}
    assert categories == {
        "instrument",
        "product",
        "specification",
        "underlying",
        "calendar",
        "convention",
        "lifecycle",
        "benchmark",
        "index",
        "observation",
        "payoff",
        "cashflow",
        "location",
        "grade",
        "party",
    }
    for r in refs:
        assert get_reference_target(r)
        assert validate_reference(r).is_valid is True

    # Round-trip the 5 newly added reference types
    for new_ref in (refs[1], refs[7], refs[8], refs[12], refs[13]):
        rt = type(new_ref).from_dict(json.loads(json.dumps(new_ref.to_dict())))
        assert rt == new_ref


def test_section_9_2_and_9_3_policies_pinning_historical_pit_and_dynamic_front_month() -> None:
    # Pin / unpin & compare
    spec_unpinned = SpecificationReference("SPEC.WTI")
    spec_v1 = pin_reference(spec_unpinned, "1.0.0")
    spec_v2 = pin_reference(spec_unpinned, "2.0.0")
    assert get_reference_version(spec_v1) == "1.0.0"
    assert get_reference_version(unpin_reference(spec_v1)) is None

    assert compare_references(spec_v1, spec_v1).relationship == "identical"
    assert compare_references(spec_v1, spec_v2).relationship == "same_target_different_version"
    assert compare_references(spec_v1, spec_unpinned).relationship == "same_target_pinned_vs_unpinned"

    # PINNED without version fails validation
    bad_pin = ProductReference(product_id="COMMODEX:PROD:WTI", policy=ReferencePolicy.PINNED)
    assert validate_reference(bad_pin).is_valid is False

    # Fixed December futures underlying (PINNED) vs dynamic front-month futures reference (DYNAMIC)
    dec_future_ref = InstrumentReference(
        instrument_id="COMMODEX:INST:WTI:2027Z",
        version="1.0.0",
        role="option_underlying",
    )
    front_month_ref = ProductReference(
        product_id="COMMODEX:PROD:WTI",
        policy=ReferencePolicy.DYNAMIC,
        selection_rule="front_month_active",
    )
    assert validate_reference(front_month_ref).is_valid is True
    assert validate_reference(
        ProductReference(product_id="COMMODEX:PROD:WTI", policy=ReferencePolicy.DYNAMIC)
    ).is_valid is False

    # Resolve DYNAMIC front-month deterministically at effective_date
    r_ctx = InstrumentResolutionContext(effective_date=date(2027, 5, 10))
    dyn_res = resolve_reference(
        front_month_ref,
        context=r_ctx,
        selection_fn=lambda ref, ctx: InstrumentReference(
            instrument_id="COMMODEX:INST:WTI:2027M",
            version="1.0.0",
        ),
    )
    assert dyn_res.policy is ReferencePolicy.DYNAMIC
    assert str(dyn_res.value.instrument_id) == "COMMODEX:INST:WTI:2027M"

    # Resolve PINNED with exact version verification (and drift rejection)
    resolver = _MockResolver(
        {
            ("COMMODEX:INST:WTI:2027Z", "1.0.0"): _MockDef("COMMODEX:INST:WTI:2027Z", "1.0.0"),
            ("SPEC.WTI", "1.0.0"): _MockDef(
                "SPEC.WTI",
                "1.0.0",
                published_at=UTCTimestamp(datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc)),
            ),
            ("SPEC.WTI", "2.0.0"): _MockDef(
                "SPEC.WTI",
                "2.0.0",
                published_at=UTCTimestamp(datetime(2027, 6, 1, 9, 0, tzinfo=timezone.utc)),
            ),
            ("SPEC.WTI", None): _MockDef("SPEC.WTI", "2.0.0"),
        }
    )
    ctx_pinned = InstrumentResolutionContext(instrument_resolver=resolver, specification_resolver=resolver)
    pinned_res = resolve_reference(dec_future_ref, context=ctx_pinned, policy=ReferencePolicy.PINNED)
    assert pinned_res.resolved_version == "1.0.0"

    # Drift detection: if resolver returns v2.0.0 when PINNED asked for v1.0.0 -> ValueError
    drift_resolver = _MockResolver({("SPEC.WTI", "1.0.0"): _MockDef("SPEC.WTI", "2.0.0")})
    with pytest.raises(ValueError, match="requested version '1.0.0'"):
        resolve_reference(spec_v1, resolver=drift_resolver, policy=ReferencePolicy.PINNED)

    # LATEST_COMPATIBLE permits newer compatible version
    latest_res = resolve_reference(spec_unpinned, resolver=resolver, policy=ReferencePolicy.LATEST_COMPATIBLE)
    assert latest_res.resolved_version == "2.0.0"

    # POINT_IN_TIME blocks future-published definitions relative to knowledge timestamp as_of
    hist_ctx = InstrumentHistoricalContext(
        effective_date=date(2027, 3, 1),
        as_of=UTCTimestamp(datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc)),
        specification_resolver=resolver,
    )
    pit_ok = resolve_reference(spec_v1, context=hist_ctx, policy=ReferencePolicy.POINT_IN_TIME)
    assert pit_ok.resolved_version == "1.0.0"
    with pytest.raises(ValueError, match="not yet known"):
        resolve_reference(spec_v2, context=hist_ctx, policy=ReferencePolicy.POINT_IN_TIME)


def test_section_9_3_reference_chain_and_cycle_detection() -> None:
    r_opt = InstrumentReference(instrument_id="COMMODEX:INST:OPT:1")
    r_fut = InstrumentReference(instrument_id="COMMODEX:INST:FUT:1")
    r_prod = ProductReference(product_id="COMMODEX:PROD:CRUDE")
    r_spec = SpecificationReference("SPEC.CRUDE", "1.0.0")

    hops = {
        get_reference_target(r_opt): r_fut,
        get_reference_target(r_fut): r_prod,
        get_reference_target(r_prod): r_spec,
    }
    chain_res = resolve_reference_chain(
        r_opt,
        next_reference_fn=lambda ref, ctx: hops.get(get_reference_target(ref)),
    )
    assert len(chain_res.chain) == 4
    assert chain_res.resolved_leaf == r_spec
    assert detect_reference_cycle({r_opt: (r_fut,), r_fut: (r_prod,), r_prod: (r_spec,)}) is None

    # Circular reference chain rejected
    cyc_hops = {
        get_reference_target(r_opt): r_fut,
        get_reference_target(r_fut): r_opt,
    }
    cyc = detect_reference_cycle({r_opt: (r_fut,), r_fut: (r_opt,)})
    assert cyc is not None and cyc[0] == cyc[-1]
    with pytest.raises(ValueError, match="Circular reference chain"):
        resolve_reference_chain(
            r_opt,
            next_reference_fn=lambda ref, ctx: cyc_hops.get(get_reference_target(ref)),
        )
