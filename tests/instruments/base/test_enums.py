"""Tests for commodex.instruments.base.enums (Sections 4.1 & 4.2)."""

from __future__ import annotations

from commodex.core.conventions.trade import enums as trade_enums
from commodex.instruments.base.enums import (
    CashFlowDirection,
    ClearingType,
    CommoditySector,
    ContractStructure,
    DependencyType,
    EconomicStructure,
    InstrumentSource,
    InstrumentType,
    LegRole,
    MarketType,
    ObligationType,
    ObservationStatus,
    PhysicalDirection,
    PositionDirection,
    PriceType,
    QuantityType,
    ReferencePolicy,
    SettlementType,
    TradeDirection,
    UnderlyingType,
    ValidationMode,
)
from commodex.instruments.specifications import enums as spec_enums


def test_section_4_1_instrument_type_extends_specifications_compatibly() -> None:
    expected = {
        "spot",
        "forward",
        "future",
        "swap",
        "option",
        "spread",
        "basket",
        "index_linked",
        "physical",
        "storage",
        "capacity",
        "transportation",
        "entitlement",
        "structured",
        "financing",
        "insurance",
        "hybrid",
        "custom",
    }
    assert {m.value for m in InstrumentType} == expected
    # Strict value-compatible superset of Specifications InstrumentType
    for spec_member in spec_enums.InstrumentType:
        base_member = InstrumentType(spec_member.value)
        assert base_member == spec_member
        assert hash(base_member) == hash(spec_member)


def test_section_4_2_all_required_enumerations_and_reused_identities() -> None:
    # Reused directly from Specifications & Core Trade Conventions where identical
    assert MarketType is spec_enums.MarketType
    assert CommoditySector is spec_enums.CommoditySector
    assert SettlementType is spec_enums.SettlementType
    assert TradeDirection is trade_enums.TradeDirection
    assert PositionDirection is trade_enums.PositionDirection
    assert CashFlowDirection is trade_enums.CashFlowDirection
    assert PhysicalDirection is trade_enums.PhysicalDirection

    # Value-compatible supersets of Specifications enums
    assert {m.value for m in spec_enums.UnderlyingType} <= {m.value for m in UnderlyingType}
    assert {m.value for m in spec_enums.QuantityType} <= {m.value for m in QuantityType}
    assert {m.value for m in spec_enums.PriceType} <= {m.value for m in PriceType}

    assert {m.value for m in EconomicStructure} == {"linear", "non_linear", "conditional", "path_dependent"}
    assert {m.value for m in ContractStructure} == {"single_leg", "multi_leg", "composite"}
    assert {"exchange", "otc", "auction", "tender"} <= {m.value for m in MarketType}
    assert {m.value for m in ClearingType} == {"centrally_cleared", "bilateral", "not_applicable"}
    assert {
        "commodity",
        "future",
        "forward",
        "swap",
        "option",
        "index",
        "basket",
        "spread",
        "observation",
        "entitlement",
    } <= {m.value for m in UnderlyingType}
    assert {"fixed", "rate_based", "profiled", "variable", "index_multiplier"} <= {m.value for m in QuantityType}
    assert {"fixed", "floating", "indexed", "formula", "conditional"} <= {m.value for m in PriceType}
    assert {m.value for m in TradeDirection} == {"buy", "sell"}
    assert {"long", "short"} <= {m.value for m in PositionDirection}
    assert {m.value for m in CashFlowDirection} == {"pay", "receive"}
    assert {m.value for m in PhysicalDirection} == {"deliver", "take_delivery"}
    assert {m.value for m in LegRole} == {"fixed", "floating", "premium", "physical", "financing", "fee", "contingent"}
    assert {"specification", "calendar", "convention", "underlying", "observation"} <= {m.value for m in DependencyType}
    assert {m.value for m in ReferencePolicy} == {
        "pinned",
        "effective_dated",
        "point_in_time",
        "latest_compatible",
        "dynamic",
    }
    assert {m.value for m in InstrumentSource} == {"user_defined", "external_provider", "synthetic", "builtin"}
    assert {m.value for m in ValidationMode} == {"structural", "contextual", "complete"}
    assert {m.value for m in ObservationStatus} == {"required", "available", "missing", "corrected"}
    assert {m.value for m in ObligationType} == {"cash", "physical", "entitlement", "service", "documentary"}


def test_section_4_orthogonality_of_family_sector_and_settlement() -> None:
    """Natural gas future, carbon future, and copper future share InstrumentType.FUTURE independently of sector/settlement."""
    gas_future = (InstrumentType.FUTURE, CommoditySector.ENERGY, SettlementType.PHYSICAL)
    carbon_future = (InstrumentType.FUTURE, CommoditySector.ENVIRONMENTAL, SettlementType.PHYSICAL)
    copper_future = (InstrumentType.FUTURE, CommoditySector.INDUSTRIAL_METALS, SettlementType.CASH)

    assert gas_future[0] is carbon_future[0] is copper_future[0] is InstrumentType.FUTURE
    assert len({gas_future[1], carbon_future[1], copper_future[1]}) == 3
    assert {gas_future[2], copper_future[2]} == {SettlementType.PHYSICAL, SettlementType.CASH}

    # InstrumentType must never contain commodity sectors or settlement methods
    inst_values = {m.value for m in InstrumentType}
    assert "energy" not in inst_values
    assert "metals" not in inst_values
    assert "cash" not in inst_values
