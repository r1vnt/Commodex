from datetime import UTC, date, datetime, time
from decimal import Decimal

import pytest

from commodex.core.conventions import trade
from commodex.core.conventions.enums import ConventionFamily
from commodex.core.conventions.trade import (
    AllocationConvention,
    AllocationMethod,
    AllocationPriceBasis,
    AllocationRemainderPolicy,
    AllocationSplit,
    CANONICAL_DIRECTION_CONVENTION,
    CashFlowDirection,
    DirectionConvention,
    ExecutionConvention,
    ExecutionMethod,
    FeeBasis,
    FeeCategory,
    PhysicalDirection,
    PositionDirection,
    QuantitySignConvention,
    QuantitySignMode,
    TradeAttribution,
    TradeContext,
    TradeConvention,
    TradeDateConvention,
    TradeDateRollPolicy,
    TradeDirection,
    TradeFeeRule,
    TradeFeeScheduleConvention,
    TradeRole,
    TradeValidationError,
    TransactionType,
    consideration_cash_flow_from_trade,
    default_transaction_type_convention,
    ensure_valid_trade_convention,
    invert_trade_direction,
    physical_from_trade,
    position_from_trade,
    validate_trade_convention,
)


def test_unified_sign_conventions_across_physical_hedges_and_spreads():
    # Canonical signs: BUY/LONG/RECEIVE/TAKE_DELIVERY = +1, SELL/SHORT/PAY/DELIVER = -1
    assert TradeDirection.BUY.sign == 1
    assert TradeDirection.SELL.sign == -1
    assert PositionDirection.LONG.sign == 1
    assert PositionDirection.SHORT.sign == -1
    assert PositionDirection.FLAT.sign == 0
    assert CashFlowDirection.RECEIVE.sign == 1
    assert CashFlowDirection.PAY.sign == -1
    assert PhysicalDirection.TAKE_DELIVERY.sign == 1
    assert PhysicalDirection.DELIVER.sign == -1

    assert position_from_trade(TradeDirection.BUY) is PositionDirection.LONG
    assert physical_from_trade(TradeDirection.BUY) is PhysicalDirection.TAKE_DELIVERY
    assert consideration_cash_flow_from_trade(TradeDirection.BUY) is CashFlowDirection.PAY
    assert physical_from_trade(TradeDirection.SELL) is PhysicalDirection.DELIVER
    assert consideration_cash_flow_from_trade(TradeDirection.SELL) is CashFlowDirection.RECEIVE
    assert invert_trade_direction(TradeDirection.BUY) is TradeDirection.SELL

    # Unsigned-with-direction mode prevents double negation
    unsigned_conv = QuantitySignConvention(mode=QuantitySignMode.UNSIGNED_WITH_DIRECTION)
    phys_long = unsigned_conv.to_signed_quantity(Decimal("10000"), PhysicalDirection.TAKE_DELIVERY)
    futures_hedge_short = unsigned_conv.to_signed_quantity(Decimal("10000"), TradeDirection.SELL)
    assert phys_long == Decimal("10000")
    assert futures_hedge_short == Decimal("-10000")
    assert phys_long + futures_hedge_short == Decimal("0")

    with pytest.raises(ValueError):
        unsigned_conv.to_signed_quantity(Decimal("-100"), TradeDirection.SELL)
    with pytest.raises(ValueError):
        unsigned_conv.to_signed_quantity(Decimal("100"))  # missing direction

    # Signed mode rejects conflicting direction
    signed_conv = QuantitySignConvention(mode=QuantitySignMode.SIGNED)
    assert signed_conv.to_signed_quantity(Decimal("-50"), PositionDirection.SHORT) == Decimal("-50")
    with pytest.raises(ValueError):
        signed_conv.to_signed_quantity(Decimal("-50"), PositionDirection.LONG)
    assert signed_conv.to_unsigned_and_position(Decimal("-50")) == (
        Decimal("50"),
        PositionDirection.SHORT,
    )


def test_execution_attribution_allocation_and_fees():
    tx = default_transaction_type_convention(
        TransactionType.FUTURE,
        default_settlement_convention_id="CME-DAILY-VM",
    )
    assert tx.is_exchange_listed is True
    assert tx.is_derivative is True

    exec_conv = ExecutionConvention(
        method=ExecutionMethod.EXCHANGE,
        venue_id="CME_NYMEX",
        clearing_house_id="CME_CLEARING",
        is_cleared=True,
        trade_role=TradeRole.PRINCIPAL,
        supports_block_trades=True,
        supports_give_up=True,
    )

    td_conv = TradeDateConvention(
        roll_policy=TradeDateRollPolicy.NEXT_TRADING_SESSION_AFTER_CUTOFF,
        trading_calendar_id="CME_NYMEX",
        session_cutoff_time=time(17, 0),
        timezone="America/New_York",
        value_date_lag_days=1,
    )
    good_attr = TradeAttribution(
        trade_date=date(2026, 6, 5),
        booking_date=date(2026, 6, 5),
        execution_timestamp=datetime(2026, 6, 5, 14, 15, tzinfo=UTC),
        value_date=date(2026, 6, 8),
    )
    assert td_conv.validate_attribution(good_attr) == ()

    bad_attr = TradeAttribution(
        trade_date=date(2026, 6, 5),
        booking_date=date(2026, 6, 4),
    )
    assert len(td_conv.validate_attribution(bad_attr)) == 2

    # Parent -> child trade allocation with exact Decimal remainder assignment
    alloc_conv = AllocationConvention(
        method=AllocationMethod.PRO_RATA,
        price_basis=AllocationPriceBasis.WEIGHTED_AVERAGE_PRICE,
        remainder_policy=AllocationRemainderPolicy.LAST_CHILD,
        quantity_increment=Decimal("1"),
        allow_give_up_allocation=True,
    )
    children = alloc_conv.allocate_parent_quantity(
        10,
        (
            AllocationSplit(child_account_id="FUND_A", weight=Decimal("1")),
            AllocationSplit(child_account_id="FUND_B", weight=Decimal("1")),
            AllocationSplit(child_account_id="FUND_C", weight=Decimal("1")),
        ),
    )
    assert children == (("FUND_A", Decimal("3")), ("FUND_B", Decimal("3")), ("FUND_C", Decimal("4")))
    assert sum(q for _, q in children) == Decimal("10")

    # Multi-basis, multi-currency fee schedule (keeps currencies strictly separate)
    fee_sched = TradeFeeScheduleConvention(
        rules=(
            TradeFeeRule(
                fee_id="CME-EXCH",
                category=FeeCategory.EXCHANGE,
                basis=FeeBasis.PER_LOT,
                rate=Decimal("1.50"),
                currency="USD",
            ),
            TradeFeeRule(
                fee_id="BROKER-UNIT",
                category=FeeCategory.BROKERAGE,
                basis=FeeBasis.PER_UNIT,
                rate=Decimal("0.005"),
                unit="bbl",
                currency="USD",
            ),
            TradeFeeRule(
                fee_id="REG-FIXED",
                category=FeeCategory.REGULATORY,
                basis=FeeBasis.FIXED,
                rate=Decimal("25"),
                currency="EUR",
            ),
            TradeFeeRule(
                fee_id="PCT-NOTIONAL",
                category=FeeCategory.EXECUTION,
                basis=FeeBasis.PERCENTAGE_OF_NOTIONAL,
                rate=Decimal("0.0001"),
                currency="USD",
                minimum_fee=Decimal("50"),
            ),
        )
    )
    totals = fee_sched.fees_by_currency(
        lots=Decimal("10"), units=Decimal("10000"), notional=Decimal("750000")
    )
    # USD: 15.00 + 50.000 + 75.0000 = 140; EUR: 25
    assert totals == {"USD": Decimal("140"), "EUR": Decimal("25")}

    conv = TradeConvention(
        convention_id="CME-CL-TRADE",
        version="1",
        transaction_type=tx,
        execution=exec_conv,
        direction=CANONICAL_DIRECTION_CONVENTION,
        quantity_sign=QuantitySignConvention(mode=QuantitySignMode.UNSIGNED_WITH_DIRECTION),
        trade_date=td_conv,
        allocation=alloc_conv,
        fees=fee_sched,
    )
    assert conv.family is ConventionFamily.TRADE
    assert ensure_valid_trade_convention(conv) is conv

    ctx = TradeContext(trade_id="T-100", commodity="WTI", venue_id="CME_NYMEX", currency="usd")
    assert ctx.to_convention_context().contract_spec["trade_id"] == "T-100"


def test_validation_catches_conflicts_and_public_exports():
    bad = TradeConvention(
        convention_id="BAD-TRADE",
        version="1",
        transaction_type=default_transaction_type_convention(TransactionType.SPOT),
        execution=ExecutionConvention(
            method=ExecutionMethod.EXCHANGE,
            is_cleared=True,
            supports_give_up=False,
        ),
        direction=DirectionConvention(buy_sign=1),
        quantity_sign=QuantitySignConvention(
            direction_convention=DirectionConvention(buy_sign=-1),
        ),
        trade_date=TradeDateConvention(
            roll_policy=TradeDateRollPolicy.NEXT_TRADING_SESSION_AFTER_CUTOFF,
        ),
        allocation=AllocationConvention(allow_give_up_allocation=True),
        fees=TradeFeeScheduleConvention(
            rules=(
                TradeFeeRule(
                    fee_id="NO-UNIT",
                    category=FeeCategory.BROKERAGE,
                    basis=FeeBasis.PER_UNIT,
                    rate=Decimal("0.01"),
                    currency="USD",
                ),
            )
        ),
    )
    issues = validate_trade_convention(bad)
    assert len(issues) == 6
    with pytest.raises(TradeValidationError):
        ensure_valid_trade_convention(bad)

    for symbol in trade.__all__:
        assert hasattr(trade, symbol)
