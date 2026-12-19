"""Tests for commodex.instruments.base.composition (Sections 25.1-25.3)."""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.conventions.types import ConventionReference
from commodex.instruments.base.base import CustomInstrument
from commodex.instruments.base.composition import (
    CompositionStructure,
    compose_instruments,
    compose_legs,
    detect_composition_cycles,
    flatten_composition,
    get_composition_capabilities,
    get_composition_dependencies,
    get_leaf_instruments,
    normalise_composition,
    reverse_composition,
    scale_composition,
    validate_composition,
)
from commodex.instruments.base.enums import (
    DependencyType,
    InstrumentCapability,
    InstrumentType,
    UnderlyingType,
)
from commodex.instruments.base.quantity import FixedQuantity
from commodex.instruments.base.types import (
    CalendarReference,
    InstrumentLeg,
    InstrumentQuantity,
    InstrumentTerms,
    InstrumentVersion,
    LegId,
    PayoffReference,
    SettlementDefinition,
    UnderlyingReference,
)
from commodex.instruments.lifecycle.types import LifecycleReference
from commodex.instruments.specifications.identifiers import InstrumentId
from commodex.instruments.specifications.types import SpecificationReference


def _make_leg_instrument(
    inst_id: str,
    *,
    itype: InstrumentType = InstrumentType.FUTURE,
    unit: str = "bbl",
    currency: str = "USD",
    lifecycle_id: str,
    caps: frozenset[InstrumentCapability] = frozenset({InstrumentCapability.LINEAR, InstrumentCapability.FINANCIAL}),
) -> CustomInstrument:
    return CustomInstrument(
        instrument_id=InstrumentId(inst_id),
        instrument_type=itype,
        specification_reference=SpecificationReference(f"SPEC.{inst_id}", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name=itype.value,
        lifecycle_reference=LifecycleReference(lifecycle_id=lifecycle_id, version="1.0.0"),
        capabilities=caps,
        terms=InstrumentTerms(
            currency=currency,
            quantity=FixedQuantity(quantity_per_lot=Decimal("1000"), unit=unit),
            calendar_references=(CalendarReference(calendar_id=f"CAL.{inst_id}"),),
            convention_references=(ConventionReference(f"CONV.{inst_id}"),),
        ),
    )


def test_section_25_1_and_25_2_structures_crack_spread_nested_flatten_and_normalise() -> None:
    assert {s.value for s in CompositionStructure} == {
        "additive",
        "signed",
        "ratio_based",
        "weighted",
        "conditional",
        "nested",
        "multi_currency",
        "multi_period",
        "physical_financial",
        "contingent",
    }

    wti = _make_leg_instrument("COMMODEX:INST:WTI:2027Z", unit="bbl", lifecycle_id="LC.WTI.Z27")
    rbob = _make_leg_instrument("COMMODEX:INST:RBOB:2027Z", unit="bbl", lifecycle_id="LC.RBOB.Z27")
    ulsd = _make_leg_instrument("COMMODEX:INST:ULSD:2027Z", unit="bbl", lifecycle_id="LC.ULSD.Z27")

    # 3:2:1 Crack spread (short 3 WTI, long 2 RBOB, long 1 ULSD)
    crack = compose_instruments(
        (wti, rbob, ulsd),
        instrument_id="COMMODEX:INST:CRACK:321:2027Z",
        specification_reference=SpecificationReference("SPEC.CRACK.321", "1.0.0"),
        structure=CompositionStructure.RATIO_BASED,
        weights=(Decimal("-3"), Decimal("2"), Decimal("1")),
    )
    assert crack.instrument_type is InstrumentType.SPREAD
    assert crack.component_weights == (Decimal("-3"), Decimal("2"), Decimal("1"))
    assert validate_composition(crack).is_valid

    # Normalise by first_leg (exact Fractions: -1, 2/3, 1/3) and by unit_sum (gross = 6 -> -1/2, 1/3, 1/6)
    norm_first = normalise_composition(crack, method="first_leg")
    assert norm_first.component_weights == (Fraction(-1, 1), Fraction(2, 3), Fraction(1, 3))
    norm_unit = normalise_composition(crack, method="unit_sum")
    assert norm_unit.component_weights == (Fraction(-1, 2), Fraction(1, 3), Fraction(1, 6))
    assert sum(abs(w) for w in norm_unit.component_weights) == 1

    # Scale & reverse preserve immutability of original crack spread
    scaled = scale_composition(crack, Decimal("10"))
    assert scaled.component_weights == (Decimal("-30"), Decimal("20"), Decimal("10"))
    assert crack.component_weights == (Decimal("-3"), Decimal("2"), Decimal("1"))

    reversed_crack = reverse_composition(crack)
    assert reversed_crack.component_weights == (Decimal("3"), Decimal("-2"), Decimal("-1"))

    # Nested composition: physical supply hedged with the crack spread (PHYSICAL_FINANCIAL + NESTED)
    phys_supply = _make_leg_instrument(
        "COMMODEX:INST:PHYS:CRUDE:2027Z",
        itype=InstrumentType.PHYSICAL,
        unit="bbl",
        lifecycle_id="LC.PHYS.Z27",
        caps=frozenset({InstrumentCapability.PHYSICAL, InstrumentCapability.PHYSICALLY_SETTLEABLE, InstrumentCapability.LINEAR}),
    )
    hedged_package = compose_instruments(
        (phys_supply, crack),
        instrument_id="COMMODEX:INST:HEDGE:PKG:2027Z",
        specification_reference=SpecificationReference("SPEC.HEDGE.PKG", "1.0.0"),
        structure=CompositionStructure.PHYSICAL_FINANCIAL,
        weights=(Decimal("1"), Decimal("2")),
    )

    # Capabilities propagate PHYSICAL + FINANCIAL + COMPOSITE + MULTI_LEG (and drop SINGLE_LEG)
    caps = get_composition_capabilities(hedged_package)
    assert {
        InstrumentCapability.COMPOSITE,
        InstrumentCapability.MULTI_LEG,
        InstrumentCapability.PHYSICAL,
        InstrumentCapability.FINANCIAL,
    } <= caps
    assert InstrumentCapability.SINGLE_LEG not in caps

    # Flattening computes exact effective weights AND preserves untouched original composite & lifecycles!
    flat = flatten_composition(hedged_package)
    assert flat.original_composite is hedged_package
    assert flat.preserves_contractual_boundaries is True
    assert len(flat.leaves) == 4
    assert [lf.effective_weight for lf in flat.leaves] == [
        Decimal("1"),
        Decimal("-6"),
        Decimal("4"),
        Decimal("2"),
    ]
    assert [lf.direction for lf in flat.leaves] == ["long", "short", "long", "long"]
    # Each leaf retains its independent lifecycle reference and full contractual path
    assert [str(lf.lifecycle_reference.lifecycle_id) for lf in flat.leaves] == [
        "LC.PHYS.Z27",
        "LC.WTI.Z27",
        "LC.RBOB.Z27",
        "LC.ULSD.Z27",
    ]
    assert flat.leaves[1].path == (
        "COMMODEX:INST:HEDGE:PKG:2027Z",
        "COMMODEX:INST:CRACK:321:2027Z",
        "COMMODEX:INST:WTI:2027Z",
    )

    # Leaf instruments & transitive dependencies
    assert len(get_leaf_instruments(hedged_package)) == 4
    deps = get_composition_dependencies(hedged_package)
    cal_ids = {d.target_id for d in deps if d.dependency_type == DependencyType.CALENDAR.value}
    assert {
        "CAL.COMMODEX:INST:PHYS:CRUDE:2027Z",
        "CAL.COMMODEX:INST:WTI:2027Z",
        "CAL.COMMODEX:INST:RBOB:2027Z",
        "CAL.COMMODEX:INST:ULSD:2027Z",
    } <= cal_ids


def test_section_25_2_and_25_3_compose_legs_dimensional_guards_and_cycle_rejection() -> None:
    leg1 = InstrumentLeg(
        leg_id=LegId("LEG.FIXED"),
        role="fixed",
        direction="pay",
        currency="EUR",
        quantity=InstrumentQuantity(quantity=Decimal("1000"), unit="MWh"),
        payoff_reference=PayoffReference(payoff_id="PAYOFF.FIXED", payoff_type="fixed"),
        settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="EUR"),
        lifecycle_reference=LifecycleReference(lifecycle_id="LC.LEG.1"),
    )
    leg2 = InstrumentLeg(
        leg_id=LegId("LEG.FLOAT"),
        role="floating",
        direction="receive",
        currency="EUR",
        quantity=InstrumentQuantity(quantity=Decimal("1000"), unit="MWh"),
        payoff_reference=PayoffReference(payoff_id="PAYOFF.TTF", payoff_type="floating"),
        settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="EUR"),
        lifecycle_reference=LifecycleReference(lifecycle_id="LC.LEG.2"),
    )
    comp_leg = compose_legs(
        (leg1, leg2),
        composition_id="SWAP.TTF.LEGS",
        structure=CompositionStructure.SIGNED,
        require_compatible_dimensions=True,
    )
    assert len(comp_leg.child_legs) == 2
    assert [str(l.leg_id) for l in comp_leg.child_legs] == ["LEG.FIXED", "LEG.FLOAT"]
    assert [l.direction for l in comp_leg.child_legs] == ["pay", "receive"]
    assert [str(l.lifecycle_reference.lifecycle_id) for l in comp_leg.child_legs] == ["LC.LEG.1", "LC.LEG.2"]
    assert validate_composition(comp_leg, require_compatible_dimensions=True).is_valid

    # Reject duplicate leg IDs
    with pytest.raises(ValueError, match="Duplicate leg_id"):
        compose_legs((leg1, leg1))

    # Reject incompatible dimensional arithmetic (bbl volume + day time)
    bad_time_inst = _make_leg_instrument("COMMODEX:INST:TIME:BAD", unit="day", lifecycle_id="LC.TIME")
    wti = _make_leg_instrument("COMMODEX:INST:WTI:OK", unit="bbl", lifecycle_id="LC.WTI")
    with pytest.raises(ValueError, match="Incompatible dimensional arithmetic"):
        compose_instruments(
            (wti, bad_time_inst),
            instrument_id="COMMODEX:INST:BAD:DIM",
            specification_reference=SpecificationReference("SPEC.BAD", "1.0.0"),
            structure=CompositionStructure.ADDITIVE,
        )

    # Detect circular linked compositions via detect_composition_cycles
    cyc_a = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:CYC:A"),
        instrument_type=InstrumentType.STRUCTURED,
        specification_reference=SpecificationReference("SPEC.CYC", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="cyc_a",
        terms=InstrumentTerms(currency="USD"),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.B",
                underlying_type=UnderlyingType.OPTION,
                instrument_id=InstrumentId("COMMODEX:INST:CYC:B"),
            ),
        ),
    )
    cyc_b = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:CYC:B"),
        instrument_type=InstrumentType.STRUCTURED,
        specification_reference=SpecificationReference("SPEC.CYC", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="cyc_b",
        terms=InstrumentTerms(currency="USD"),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.A",
                underlying_type=UnderlyingType.OPTION,
                instrument_id=InstrumentId("COMMODEX:INST:CYC:A"),
            ),
        ),
    )
    cycles = detect_composition_cycles((cyc_a, cyc_b))
    assert len(cycles) == 1

    # Non-linear component inside a composite strips LINEAR and propagates NON_LINEAR/CONTINGENT
    opt = _make_leg_instrument(
        "COMMODEX:INST:OPT:Z27",
        itype=InstrumentType.OPTION,
        unit="bbl",
        lifecycle_id="LC.OPT",
        caps=frozenset({InstrumentCapability.NON_LINEAR, InstrumentCapability.EXERCISABLE, InstrumentCapability.CONTINGENT}),
    )
    structured = compose_instruments(
        (wti, opt),
        instrument_id="COMMODEX:INST:STRUCT:OPT_HEDGE",
        specification_reference=SpecificationReference("SPEC.STRUCT", "1.0.0"),
        structure=CompositionStructure.CONTINGENT,
    )
    scaps = get_composition_capabilities(structured)
    assert InstrumentCapability.NON_LINEAR in scaps
    assert InstrumentCapability.CONTINGENT in scaps
    assert InstrumentCapability.LINEAR not in scaps
