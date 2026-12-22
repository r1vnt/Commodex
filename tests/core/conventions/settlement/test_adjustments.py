from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions.settlement import (
    CashObligation,
    PhysicalObligation,
    SettlementAdjustment,
    SettlementPeriod,
    adjustments_by_obligation,
    apply_cash_adjustments,
    apply_quantity_adjustments,
    reverse_adjustment,
    total_cash_adjustments,
    total_quantity_adjustments,
)

DUE = date(2026, 1, 5)
CASH = CashObligation("vm", "C1", "CPTY", "HOLDER", DUE, "SET", "1", Decimal(100), "USD")
PHYS = PhysicalObligation("dlv", "C1", "S", "B", DUE, "SET", "1", Decimal(1000), "bbl", "WTI", "Cushing",
                          SettlementPeriod(date(2026, 1, 1), date(2026, 2, 1)))


def _amt(aid, amount, ccy="USD", ref=None):
    return SettlementAdjustment(aid, "correction", amount=Decimal(amount), currency=ccy, reference_obligation_id=ref)


def _qty(aid, qty, unit="bbl", ref=None):
    return SettlementAdjustment(aid, "quantity", quantity=Decimal(qty), quantity_unit=unit, reference_obligation_id=ref)


def test_totals_enforce_currency_and_unit():
    assert total_cash_adjustments([_amt("a", 5), _amt("b", -2)], currency="USD") == 3
    assert total_cash_adjustments([], currency="USD") == 0
    with pytest.raises(ValueError, match="does not match settlement currency"):
        total_cash_adjustments([_amt("a", 5, "EUR")], currency="USD")
    with pytest.raises(ValueError, match="^Variation settlement adjustments must carry"):
        total_cash_adjustments([_qty("q", 1)], currency="USD", label="Variation settlement")
    with pytest.raises(TypeError):
        total_cash_adjustments([object()], currency="USD")  # type: ignore[list-item]
    assert total_quantity_adjustments([_qty("q", -10)], quantity_unit="bbl") == -10
    with pytest.raises(ValueError, match="unit"):
        total_quantity_adjustments([_qty("q", 1, "t")], quantity_unit="bbl")


def test_apply_cash_adjustments_flips_direction_and_drops_zero():
    up = apply_cash_adjustments(CASH, [_amt("a", 20, ref="vm")])
    assert (up.amount, up.payer_id, up.obligation_id) == (Decimal(120), "CPTY", "vm")
    flipped = apply_cash_adjustments(CASH, [_amt("a", -130)])
    assert (flipped.amount, flipped.payer_id, flipped.receiver_id) == (Decimal(30), "HOLDER", "CPTY")
    assert apply_cash_adjustments(CASH, [_amt("a", -100)]) is None
    assert apply_cash_adjustments(CASH, [_amt("a", -100)], emit_zero=True).amount == 0
    assert CASH.amount == 100  # original untouched
    with pytest.raises(ValueError, match="other obligations"):
        apply_cash_adjustments(CASH, [_amt("a", 1, ref="someone-else")])


def test_apply_quantity_adjustments_rejects_reversal():
    assert apply_quantity_adjustments(PHYS, [_qty("q", -50, ref="dlv")]).quantity == 950
    assert apply_quantity_adjustments(PHYS, [_qty("q", -1000)]) is None
    with pytest.raises(ValueError, match="below zero"):
        apply_quantity_adjustments(PHYS, [_qty("q", -1001)])


def test_grouping_and_reversal():
    adjs = [_amt("a", 1, ref="vm"), _amt("b", 2), _amt("c", 3, ref="vm")]
    grouped = adjustments_by_obligation(adjs)
    assert [a.adjustment_id for a in grouped["vm"]] == ["a", "c"] and len(grouped[None]) == 1

    both = SettlementAdjustment("x", "assay", amount=Decimal(5), currency="USD", quantity=Decimal(-2),
                                quantity_unit="t", effective_date=DUE, reference_obligation_id="vm")
    rev = reverse_adjustment(both, reason="booked twice")
    assert (rev.amount, rev.quantity, rev.adjustment_type) == (Decimal(-5), Decimal(2), "reversal")
    assert rev.adjustment_id == "x:reversal" and rev.parameters["reverses"] == "x"
    assert rev.effective_date == DUE and rev.reference_obligation_id == "vm"
    assert total_cash_adjustments([both, rev], currency="USD") == 0
    with pytest.raises(ValueError):
        reverse_adjustment(both, reason=" ")
