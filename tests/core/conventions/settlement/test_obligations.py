"""Tests for settlement_obligations (cash) and delivery_obligations (physical)."""

from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions.settlement import (
    CashObligation,
    PhysicalObligation,
    SettlementConvention,
    SettlementPeriod,
    bilateral_cash_positions,
    cash_balances,
    cash_obligation_from_amount,
    cash_totals_by_currency,
    consolidate_deliveries,
    delivery_balances,
    physical_obligation_from_quantity,
    signed_cash_amount,
    signed_delivery_quantity,
    split_cash_obligation,
    split_delivery_by_period,
)

CONV = SettlementConvention("SET", "1", "hybrid")
DUE = date(2026, 1, 5)
JAN = SettlementPeriod(date(2026, 1, 1), date(2026, 2, 1))


def _cash(oid, payer, receiver, amount, ccy="USD"):
    return CashObligation(oid, "C1", payer, receiver, DUE, "SET", "1", Decimal(amount), ccy)


def _phys(oid, payer, receiver, qty, *, unit="bbl", loc="Cushing", period=JAN):
    return PhysicalObligation(oid, "C1", payer, receiver, DUE, "SET", "1", Decimal(qty), unit, "WTI", loc, period)


# -- cash ---------------------------------------------------------------------


def test_cash_obligation_from_signed_amount():
    gain = cash_obligation_from_amount(
        Decimal("12.5"), convention=CONV, contract_id="C1",
        positive_payer="CPTY", positive_receiver="HOLDER", due_date=DUE, currency="USD",
    )
    assert (gain.payer_id, gain.receiver_id, gain.amount) == ("CPTY", "HOLDER", Decimal("12.5"))
    assert gain.obligation_id == "C1:final_settlement:2026-01-05:cash"
    assert gain.reference == CONV.reference

    loss = cash_obligation_from_amount(
        -3, convention=CONV, contract_id="C1", positive_payer="CPTY", positive_receiver="HOLDER",
        due_date=DUE, currency="USD", event="daily_variation", obligation_id="vm-1",
    )
    assert (loss.payer_id, loss.amount, loss.obligation_id) == ("HOLDER", Decimal(3), "vm-1")

    kwargs = dict(convention=CONV, contract_id="C1", positive_payer="A", positive_receiver="B",
                  due_date=DUE, currency="USD")
    assert cash_obligation_from_amount(0, **kwargs) is None
    assert cash_obligation_from_amount(0, emit_zero=True, **kwargs).amount == 0
    with pytest.raises(TypeError):
        cash_obligation_from_amount(1, **{**kwargs, "convention": object()})


def test_cash_positions_are_per_currency_and_not_netting():
    obs = [_cash("1", "A", "B", 100), _cash("2", "B", "A", 30), _cash("3", "B", "C", 10, "EUR"), _phys("p", "A", "B", 5)]
    assert dict(cash_balances(obs)) == {
        ("A", "USD"): Decimal(-70), ("B", "EUR"): Decimal(-10),
        ("B", "USD"): Decimal(70), ("C", "EUR"): Decimal(10),
    }
    assert dict(bilateral_cash_positions(obs)) == {("A", "B", "USD"): Decimal(-70), ("B", "C", "EUR"): Decimal(-10)}
    assert dict(cash_totals_by_currency(obs)) == {"EUR": Decimal(10), "USD": Decimal(130)}
    assert signed_cash_amount(obs[0], "B") == 100 and signed_cash_amount(obs[0], "A") == -100
    assert signed_cash_amount(obs[0], "Z") == 0
    with pytest.raises(TypeError):
        cash_balances([object()])  # type: ignore[list-item]


def test_split_cash_obligation_is_exact():
    ob = _cash("inv", "A", "B", "100.00")
    parts = split_cash_obligation(ob, [Decimal("60.00"), Decimal("40.00")])
    assert [p.obligation_id for p in parts] == ["inv#1", "inv#2"]
    assert sum(p.amount for p in parts) == ob.amount
    named = split_cash_obligation(ob, {"deposit": 10, "balance": 90})
    assert [p.obligation_id for p in named] == ["inv#deposit", "inv#balance"]
    with pytest.raises(ValueError, match="sum"):
        split_cash_obligation(ob, [50, 49])
    with pytest.raises(ValueError):
        split_cash_obligation(ob, [110, -10])
    with pytest.raises(ValueError):
        split_cash_obligation(ob, [])


# -- physical -------------------------------------------------------------------


def test_physical_obligation_from_signed_quantity():
    ob = physical_obligation_from_quantity(
        -1000, convention=CONV, contract_id="C1", positive_deliverer="SELLER", positive_receiver="BUYER",
        due_date=DUE, quantity_unit="bbl", commodity_id="WTI", delivery_location="Cushing", delivery_period=JAN,
    )
    assert (ob.payer_id, ob.receiver_id, ob.quantity) == ("BUYER", "SELLER", Decimal(1000))
    assert ob.obligation_id == "C1:physical_delivery:2026-01-05:physical"
    assert physical_obligation_from_quantity(
        0, convention=CONV, contract_id="C1", positive_deliverer="S", positive_receiver="B", due_date=DUE,
        quantity_unit="bbl", commodity_id="WTI", delivery_location="X", delivery_period=JAN,
    ) is None


def test_delivery_balances_keep_units_and_locations_apart():
    obs = [_phys("1", "S", "B", 100), _phys("2", "B", "S", 40), _phys("3", "S", "B", 7, unit="t"),
           _phys("4", "S", "B", 5, loc="Houston"), _cash("c", "B", "S", 999)]
    bal = delivery_balances(obs)
    assert bal[("B", "WTI", "bbl", "Cushing")] == 60 and bal[("S", "WTI", "bbl", "Cushing")] == -60
    assert bal[("B", "WTI", "t", "Cushing")] == 7
    assert bal[("B", "WTI", "bbl", "Houston")] == 5
    assert signed_delivery_quantity(obs[0], "S") == -100 and signed_delivery_quantity(obs[0], "X") == 0


def test_split_delivery_by_period_prorates_and_sums_exactly():
    ob = _phys("d", "S", "B", 1000)
    halves = (SettlementPeriod(date(2026, 1, 1), date(2026, 1, 11)),
              SettlementPeriod(date(2026, 1, 11), date(2026, 2, 1)))
    parts = split_delivery_by_period(ob, halves, decimal_places=2)
    assert [p.quantity for p in parts] == [Decimal("322.58"), Decimal("677.42")]
    assert sum(p.quantity for p in parts) == 1000
    assert parts[0].obligation_id == "d#2026-01-01" and parts[1].delivery_period == halves[1]

    exact = split_delivery_by_period(ob, halves)
    assert sum(p.quantity for p in exact) == 1000
    with pytest.raises(ValueError, match="start and end"):
        split_delivery_by_period(ob, halves[:1])
    with pytest.raises(ValueError, match="contiguous"):
        split_delivery_by_period(ob, (halves[0], SettlementPeriod(date(2026, 1, 12), date(2026, 2, 1))))


def test_consolidate_deliveries_merges_routes_without_netting():
    obs = [_phys("1", "S", "B", 100), _phys("2", "S", "B", 50), _phys("3", "B", "S", 30), _phys("4", "S", "B", 5, loc="Houston")]
    merged = consolidate_deliveries(obs)
    assert [(m.obligation_id, m.quantity) for m in merged] == [
        ("1+2", Decimal(150)), ("3", Decimal(30)), ("4", Decimal(5)),
    ]
    with pytest.raises(TypeError):
        consolidate_deliveries([_cash("c", "A", "B", 1)])  # type: ignore[list-item]
