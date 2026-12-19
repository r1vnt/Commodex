"""Tests for commodex.instruments.base.direction (Sections 14.1 - 14.3)."""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.units.types import ExposureQuantity, PhysicalQuantity
from commodex.instruments.base.direction import (
    ALL_DIRECTION_ENUMS,
    CashFlowDirection,
    EntitlementDirection,
    FinancingDirection,
    OptionDirection,
    PhysicalDirection,
    PositionDirection,
    StorageDirection,
    TradeDirection,
    TransportationDirection,
    get_cashflow_direction,
    get_direction_sign,
    get_physical_direction,
    normalise_position_direction,
    normalise_trade_direction,
    reverse_direction,
    to_signed_quantity,
    to_unsigned_quantity,
    validate_direction,
)


def test_section_14_1_all_nine_independent_direction_domains() -> None:
    assert len(ALL_DIRECTION_ENUMS) == 9
    assert {m.value for m in TradeDirection} == {"buy", "sell"}
    assert {"long", "short"} <= {m.value for m in PositionDirection}
    assert {m.value for m in CashFlowDirection} == {"pay", "receive"}
    assert {m.value for m in PhysicalDirection} == {"deliver", "take_delivery"}
    assert {m.value for m in FinancingDirection} == {"borrow", "lend"}
    assert {m.value for m in OptionDirection} == {"holder", "writer"}
    assert {m.value for m in StorageDirection} == {"inject", "withdraw"}
    assert {m.value for m in TransportationDirection} == {"entry", "exit"}
    assert {m.value for m in EntitlementDirection} == {"transfer", "receive"}

    # Non-interchangeability: option holder cannot silently become a trade/position/physical direction
    with pytest.raises(TypeError, match="not interchangeable"):
        normalise_trade_direction(PositionDirection.LONG)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="not interchangeable"):
        normalise_position_direction(OptionDirection.HOLDER)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Cannot infer PhysicalDirection"):
        get_physical_direction(OptionDirection.HOLDER)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Cannot infer CashFlowDirection"):
        get_cashflow_direction(StorageDirection.INJECT)  # type: ignore[arg-type]


def test_section_14_2_and_14_3_sign_conventions_and_all_nine_functions() -> None:
    # Reporting-party sign table (Section 14.2)
    assert get_direction_sign(CashFlowDirection.RECEIVE) == 1
    assert get_direction_sign(CashFlowDirection.PAY) == -1
    assert get_direction_sign(PhysicalDirection.TAKE_DELIVERY) == 1
    assert get_direction_sign(PhysicalDirection.DELIVER) == -1
    assert get_direction_sign(PositionDirection.LONG) == 1
    assert get_direction_sign(PositionDirection.SHORT) == -1
    assert get_direction_sign(PositionDirection.FLAT) == 0
    assert get_direction_sign(FinancingDirection.LEND) == 1
    assert get_direction_sign(FinancingDirection.BORROW) == -1
    assert get_direction_sign(OptionDirection.HOLDER) == 1
    assert get_direction_sign(OptionDirection.WRITER) == -1
    assert get_direction_sign(StorageDirection.INJECT) == 1
    assert get_direction_sign(StorageDirection.WITHDRAW) == -1
    assert get_direction_sign(TransportationDirection.ENTRY) == 1
    assert get_direction_sign(TransportationDirection.EXIT) == -1
    assert get_direction_sign(EntitlementDirection.RECEIVE) == 1
    assert get_direction_sign(EntitlementDirection.TRANSFER) == -1

    # Unsigned magnitude -> signed quantity (Decimal, Fraction, and Core Units PhysicalQuantity)
    assert to_signed_quantity(Decimal("1000"), PositionDirection.LONG) == Decimal("1000")
    assert to_signed_quantity(Decimal("1000"), PositionDirection.SHORT) == Decimal("-1000")
    assert to_signed_quantity(Fraction(5, 2), CashFlowDirection.PAY) == Fraction(-5, 2)
    pq = PhysicalQuantity(Decimal("500"), "barrel", commodity_id="CRUDE_OIL")
    eq = to_signed_quantity(pq, PhysicalDirection.DELIVER)
    assert isinstance(eq, ExposureQuantity)
    assert eq.magnitude == Decimal("-500")

    # Double-negation guard: negative magnitude + explicit SHORT must be rejected!
    with pytest.raises(ValueError, match="Unsigned magnitude must be non-negative"):
        to_signed_quantity(Decimal("-100"), PositionDirection.SHORT)

    # Signed -> (unsigned, direction)
    assert to_unsigned_quantity(Decimal("-250"), direction_type=CashFlowDirection) == (
        Decimal("250"),
        CashFlowDirection.PAY,
    )
    assert to_unsigned_quantity(Decimal("250"), direction_type=PhysicalDirection) == (
        Decimal("250"),
        PhysicalDirection.TAKE_DELIVERY,
    )
    assert to_unsigned_quantity(Decimal("0"), direction_type=PositionDirection) == (
        Decimal("0"),
        PositionDirection.FLAT,
    )
    assert to_unsigned_quantity(eq, direction_type=PhysicalDirection) == (
        Decimal("500"),
        PhysicalDirection.DELIVER,
    )

    # Reverse preserves exact enum type
    assert reverse_direction(TradeDirection.BUY) is TradeDirection.SELL
    assert reverse_direction(OptionDirection.HOLDER) is OptionDirection.WRITER
    assert reverse_direction(StorageDirection.INJECT) is StorageDirection.WITHDRAW
    assert reverse_direction(TransportationDirection.ENTRY) is TransportationDirection.EXIT
    assert reverse_direction(EntitlementDirection.TRANSFER) is EntitlementDirection.RECEIVE

    # Normalisation & derivation helpers
    assert normalise_trade_direction("BUY") is TradeDirection.BUY
    assert normalise_trade_direction("sale") is TradeDirection.SELL
    assert normalise_position_direction("SHORT") is PositionDirection.SHORT
    assert get_cashflow_direction(TradeDirection.BUY) is CashFlowDirection.PAY
    assert get_cashflow_direction(Decimal("125.50")) is CashFlowDirection.RECEIVE
    assert get_physical_direction(TradeDirection.BUY) is PhysicalDirection.TAKE_DELIVERY
    assert get_physical_direction(Decimal("-100")) is PhysicalDirection.DELIVER

    # validate_direction checks domain conformance AND double-sign hazard
    assert validate_direction(PositionDirection.SHORT, expected_type=PositionDirection, magnitude=Decimal("100")).is_valid is True
    bad_domain = validate_direction(TradeDirection.BUY, expected_type=PositionDirection)
    assert bad_domain.is_valid is False and bad_domain.errors[0].code == "DIR_WRONG_DOMAIN"
    bad_double = validate_direction(PositionDirection.SHORT, expected_type=PositionDirection, magnitude=Decimal("-100"))
    assert bad_double.is_valid is False and bad_double.errors[0].code == "DIR_NEGATIVE_MAGNITUDE_DOUBLE_SIGN"
