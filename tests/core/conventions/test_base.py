"""Unit tests for commodex.core.conventions.base (Sections 4.1-4.4)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core.conventions import (
    ConventionContext,
    ConventionFamily,
    ConventionMetadata,
    ConventionReference,
    ConventionSource,
    ConventionSpec,
    ConventionStatus,
    base,
)
from commodex.core.conventions.base import (
    BaseConvention,
    CalendarDependentConvention,
    CompositeConvention,
    ContextualConvention,
    ConventionResult,
    ParameterizedConvention,
    UnitAwareConvention,
)
from commodex.core.conventions.overrides import OverrideOperation, create_override


def test_base_convention_reuses_core_types_and_half_open_effectivity():
    assert base.ConventionSpec is ConventionSpec
    assert base.ConventionReference is ConventionReference

    conv = ParameterizedConvention(
        convention_id="CUSTOM.DAYCOUNT.ACT360",
        version="1.0.0",
        family=ConventionFamily.DAY_COUNT,
        effective_from=date(2026, 1, 1),
        effective_to=date(2027, 1, 1),
        parameters={"denominator": 360},
        required_parameters=frozenset({"denominator"}),
        metadata=ConventionMetadata(
            description="Half-open effective period test",
            sources=(ConventionSource(provider="desk"),),
        ),
    )
    conv.validate()

    # Half-open [2026-01-01, 2027-01-01)
    assert conv.is_effective(date(2025, 12, 31)) is False
    assert conv.is_effective(date(2026, 1, 1)) is True
    assert conv.is_effective(date(2026, 12, 31)) is True
    assert conv.is_effective(date(2027, 1, 1)) is False
    assert conv.is_effective(None) is False
    assert conv.is_applicable(ConventionContext(effective_date=date(2026, 6, 1))) is True
    assert conv.is_applicable(ConventionContext(effective_date=date(2027, 1, 1))) is False
    assert conv.is_deprecated() is False
    assert conv.get_metadata().description == "Half-open effective period test"

    # Rejects degenerate/inverted half-open range [d, d)
    with pytest.raises(ValueError, match="effective_from < effective_to"):
        ParameterizedConvention(
            convention_id="BAD.RANGE",
            version="1",
            family=ConventionFamily.DAY_COUNT,
            effective_from=date(2026, 1, 1),
            effective_to=date(2026, 1, 1),
        )

    # Deprecated & withdrawn conventions
    dep = ParameterizedConvention(
        convention_id="OLD.CONV",
        version="1",
        family=ConventionFamily.PAYMENT,
        status=ConventionStatus.DEPRECATED,
    )
    assert dep.is_deprecated() is True
    withdrawn = ParameterizedConvention(
        convention_id="GONE.CONV",
        version="1",
        family=ConventionFamily.PAYMENT,
        status=ConventionStatus.WITHDRAWN,
    )
    assert withdrawn.is_deprecated() is True
    assert withdrawn.is_applicable(ConventionContext()) is False


def test_immutability_with_parameters_with_override_roundtrip_and_equivalence():
    conv = ParameterizedConvention(
        convention_id="GAS.PAY.BASE",
        version="1",
        family=ConventionFamily.PAYMENT,
        parameters={"lag_days": 5, "currency": "USD"},
        required_parameters=frozenset({"lag_days"}),
    )

    updated = conv.with_parameters(lag_days=10)
    assert conv.parameters["lag_days"] == 5  # original untouched
    assert updated.parameters["lag_days"] == 10
    assert conv.equivalent_to(updated) is False

    ov = create_override(
        override_id="OV-1",
        target_convention_id="GAS.PAY.BASE",
        field_path="lag_days",
        operation=OverrideOperation.REPLACE,
        value=10,
    )
    via_ov = conv.with_override(ov)
    assert via_ov.equivalent_to(updated) is True
    assert via_ov.fingerprint() == updated.fingerprint()

    # to_dict / from_dict lossless round-trip
    restored = ParameterizedConvention.from_dict(updated.to_dict())
    assert restored == updated
    assert restored.fingerprint() == updated.fingerprint()


def test_specialized_bases_dependencies_composition_extensibility_and_result():
    cal_conv = CalendarDependentConvention(
        convention_id="CAL.SETTLE",
        version="1",
        family=ConventionFamily.SETTLEMENT,
        calendar_ids=("BUSINESS.USNY", "BUSINESS.TARGET2"),
        calendar_version="2026.1",
    )
    cal_conv.validate()
    assert cal_conv.get_dependencies().calendar_ids == ("BUSINESS.USNY", "BUSINESS.TARGET2")

    unit_conv = UnitAwareConvention(
        convention_id="UNIT.CRUDE",
        version="1",
        family=ConventionFamily.QUOTATION,
        unit_expressions=("USD/bbl", "bbl"),
        currency="USD",
    )
    unit_conv.validate()
    assert unit_conv.get_dependencies().unit_expressions == ("USD/bbl", "bbl")

    bad_unit = UnitAwareConvention(
        convention_id="UNIT.BAD",
        version="1",
        family=ConventionFamily.QUOTATION,
        unit_expressions=("NOT_A_REAL_UNIT",),
    )
    with pytest.raises(Exception):
        bad_unit.validate()

    ctx_conv = ContextualConvention(
        convention_id="CTX.PRICING",
        version="1",
        family=ConventionFamily.PRICING,
        required_context=frozenset({"commodity_id", "currency"}),
        require_context_on_validate=True,
    )
    assert ctx_conv.get_required_context() == frozenset({"commodity_id", "currency"})
    assert ctx_conv.is_applicable(ConventionContext(commodity_id="OIL")) is False
    assert ctx_conv.is_applicable(ConventionContext(commodity_id="OIL", currency="USD")) is True
    with pytest.raises(ValueError, match="ConventionContext is required"):
        ctx_conv.validate()
    ctx_conv.validate(ConventionContext(commodity_id="OIL", currency="USD"))

    comp = CompositeConvention(
        convention_id="COMP.OIL",
        version="1",
        family=ConventionFamily.SETTLEMENT,
        components={
            "settlement": cal_conv,
            "quotation": unit_conv,
            "payment": ConventionReference("EXT.PAY", "2"),
        },
    )
    comp.validate()
    deps = comp.get_dependencies()
    assert deps.calendar_ids == ("BUSINESS.USNY", "BUSINESS.TARGET2")
    assert deps.unit_expressions == ("USD/bbl", "bbl")
    assert ConventionReference("EXT.PAY", "2") in deps.references

    # External custom declarative subclass (no generic calculate() required!)
    @dataclass(frozen=True, kw_only=True)
    class ExternalCustomConvention(BaseConvention):
        custom_code: str

        def validate(self, context: ConventionContext | None = None) -> None:
            if not self.custom_code:
                raise ValueError("custom_code required")

    ext = ExternalCustomConvention(
        convention_id="EXT.CUSTOM",
        version="1",
        family=ConventionFamily.TRADE,
        custom_code="DESK-ALPHA",
    )
    ext.validate()
    assert not hasattr(ext, "calculate")
    assert ExternalCustomConvention.from_dict(ext.to_dict()) == ext

    res = ConventionResult(
        convention_id=unit_conv.convention_id,
        convention_version=unit_conv.version,
        family=unit_conv.family,
        value=Decimal("75.50"),
        unit="USD/bbl",
        currency="USD",
        effective_date=date(2026, 6, 1),
        as_of=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        fingerprint=unit_conv.fingerprint(),
    )
    assert res.value == Decimal("75.50")

    for symbol in base.__all__:
        assert hasattr(base, symbol)
