"""Hypothesis property-based invariant tests for instrument specifications (Section 24.5)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from hypothesis import given, settings, strategies as st
import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.enums import InstrumentType, MarketType
from commodex.instruments.specifications.integration import (
    calculate_gas_delivery_quantity,
    calculate_specification_tick_value,
    convert_specification_quantity,
)
from commodex.instruments.specifications.overrides import (
    EffectiveSpecificationOverride,
    apply_specification_override,
)
from commodex.instruments.specifications.registry import SpecificationRegistry
from commodex.instruments.specifications.serialisation import (
    fingerprint,
    from_bytes,
    from_json,
    to_bytes,
    to_json,
)
from commodex.instruments.specifications.validation import validate_specification
from commodex.instruments.specifications.versioning import SpecificationVersionStore

_POS_DECIMALS = st.decimals(
    min_value=Decimal("0.0001"),
    max_value=Decimal("100000"),
    allow_nan=False,
    allow_infinity=False,
    places=4,
)


def _make_spec(spec_id: str, lot_size: Decimal, tick_size: Decimal, start: date | None = None, end: date | None = None) -> ProductSpecification:
    return ProductSpecification(
        specification_id=spec_id,
        version="1.0.0",
        product_id=f"P_{spec_id}",
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.FUTURE,
        name=f"Prop {spec_id}",
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": tick_size},
        quantity={"lot_size": lot_size, "quantity_unit": "bbl"},
        settlement={"method": "cash", "currency": "USD", "benchmark_id": "BMK.PROP"},
        lifecycle={"expiry": "monthly"},
        effective_period=EffectivePeriod(start=start, end=end),
    )


# Invariant 1: Positive price increment & positive linear quantity -> positive tick value
@given(tick=_POS_DECIMALS, qty=_POS_DECIMALS, mult=st.integers(min_value=1, max_value=100))
@settings(max_examples=40)
def test_property_positive_tick_value(tick: Decimal, qty: Decimal, mult: int) -> None:
    res = calculate_specification_tick_value(tick, qty, currency="USD", contract_multiplier=mult)
    assert res.tick_value > Decimal("0")
    assert res.tick_value == tick * qty * Decimal(mult)


# Invariant 2: Equivalent dimensional representations produce equivalent exposures
@given(tonnes=st.integers(min_value=1, max_value=100000))
@settings(max_examples=30)
def test_property_dimensional_equivalence(tonnes: int) -> None:
    kg = convert_specification_quantity(tonnes, "tonne", "kg")
    back_to_tonnes = convert_specification_quantity(kg, "kg", "tonne")
    assert kg == Decimal(tonnes) * Decimal("1000")
    assert back_to_tonnes == Decimal(tonnes)


# Invariants 3, 4, 5: Serialisation round-trip, immutable override, deterministic fingerprint
@given(lot=_POS_DECIMALS, tick=_POS_DECIMALS, new_lot=_POS_DECIMALS)
@settings(max_examples=30)
def test_property_serialisation_override_immutability_and_fingerprints(
    lot: Decimal, tick: Decimal, new_lot: Decimal
) -> None:
    spec = _make_spec("PROP.RT", lot, tick)
    # 5. Identical inputs -> identical fingerprints
    assert fingerprint(spec) == fingerprint(_make_spec("PROP.RT", lot, tick))
    # 3. Valid specifications survive JSON and bytes round-trips
    assert from_json(to_json(spec)) == spec
    assert from_bytes(to_bytes(spec)) == spec
    assert fingerprint(from_bytes(to_bytes(spec))) == fingerprint(spec)
    # 4. Override never mutates original specification
    orig_fp = fingerprint(spec)
    ovr = EffectiveSpecificationOverride(
        override_id="PROP-OVR",
        target_specification_id="PROP.RT",
        field_path=("quantity", "lot_size"),
        value=new_lot,
    )
    res = apply_specification_override(spec, ovr)
    assert spec.quantity["lot_size"] == lot
    assert fingerprint(spec) == orig_fp
    assert res.effective_specification.quantity["lot_size"] == new_lot


# Invariant 6: Registry resolution is independent of insertion order
@given(perm=st.permutations([0, 1, 2, 3]))
@settings(max_examples=24)
def test_property_registry_order_independence(perm: list[int]) -> None:
    specs = [_make_spec(f"ORD.{i}", Decimal(100 * (i + 1)), Decimal("0.01")) for i in range(4)]
    reg_base = SpecificationRegistry(specs)
    reg_perm = SpecificationRegistry([specs[i] for i in perm])
    assert reg_base.create_snapshot(snapshot_id="S").fingerprint == reg_perm.create_snapshot(snapshot_id="S").fingerprint
    assert reg_base.list_products() == reg_perm.list_products()


# Invariant 7: Historical queries exclude unavailable future definitions
@given(gap_days=st.integers(min_value=1, max_value=180))
@settings(max_examples=25)
def test_property_historical_excludes_future_publications(gap_days: int) -> None:
    store = SpecificationVersionStore()
    pub_v1 = datetime(2027, 1, 1, tzinfo=UTC)
    pub_v2 = pub_v1 + timedelta(days=gap_days)
    v1 = _make_spec("PROP.HIST", Decimal("1000"), Decimal("0.01"), start=date(2027, 1, 1))
    v2 = ProductSpecification.from_dict({**v1.to_dict(), "version": "2.0.0"})
    store.register_version(v1, published_at=pub_v1, recorded_at=pub_v1)
    store.register_version(v2, supersedes="1.0.0", published_at=pub_v2, recorded_at=pub_v2)
    before_v2 = pub_v2 - timedelta(seconds=1)
    found = store.get_version_as_of("PROP.HIST", date(2027, 6, 1), before_v2)
    assert found.record.product_specification_version == "1.0.0"


# Invariant 8: Invalid component combinations cannot produce validated specifications
@given(bad_tick=st.decimals(min_value=Decimal("-100"), max_value=Decimal("0"), allow_nan=False, allow_infinity=False, places=2))
@settings(max_examples=25)
def test_property_invalid_tick_never_validates(bad_tick: Decimal) -> None:
    spec = _make_spec("PROP.BAD", Decimal("1000"), bad_tick)
    assert validate_specification(spec).is_valid is False


# Invariant 9: Delivery interval partitions reconstruct aggregate quantity
@given(
    span1=st.integers(min_value=1, max_value=60),
    span2=st.integers(min_value=1, max_value=60),
    daily_rate=st.integers(min_value=1, max_value=5000),
)
@settings(max_examples=30)
def test_property_delivery_partition_additivity(span1: int, span2: int, daily_rate: int) -> None:
    d0 = date(2027, 1, 1)
    d1 = d0 + timedelta(days=span1)
    d2 = d1 + timedelta(days=span2)
    _, q_part1 = calculate_gas_delivery_quantity(d0, d1, daily_rate=daily_rate)
    _, q_part2 = calculate_gas_delivery_quantity(d1, d2, daily_rate=daily_rate)
    _, q_whole = calculate_gas_delivery_quantity(d0, d2, daily_rate=daily_rate)
    assert q_part1 + q_part2 == q_whole


# Invariant 10: Unknown external identifiers cannot silently resolve to unrelated products
@given(unknown_id=st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._", min_size=4, max_size=20))
@settings(max_examples=30)
def test_property_unknown_identifier_never_resolves(unknown_id: str) -> None:
    reg = SpecificationRegistry([_make_spec("KNOWN.SPEC.1", Decimal("1000"), Decimal("0.01"))])
    if unknown_id == "KNOWN.SPEC.1":
        return
    with pytest.raises(LookupError):
        reg.get(unknown_id)
