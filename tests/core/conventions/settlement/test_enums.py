import pytest

from commodex.core.conventions import settlement
from commodex.core.conventions.settlement import enums
from commodex.core.conventions.settlement.enums import SettlementEvent, SettlementMethod


@pytest.mark.parametrize("name", enums.__all__)
def test_public_imports_and_wire_values(name):
    enum_cls = getattr(enums, name)
    assert name in settlement.__all__
    assert getattr(settlement, name) is enum_cls
    for member in enum_cls:
        assert member.value == member.name.lower()
        assert enum_cls(member.name.lower()) is member


def test_settlement_method_members():
    expected = (
        "CASH",
        "PHYSICAL",
        "OPTIONAL",
        "HYBRID",
        "IN_KIND",
        "NET_CASH",
        "GROSS_CASH",
        "NET_PHYSICAL",
        "GROSS_PHYSICAL",
    )
    assert tuple(member.name for member in SettlementMethod) == expected


def test_settlement_event_members():
    expected = (
        "DAILY_VARIATION",
        "INTRADAY_VARIATION",
        "FINAL_SETTLEMENT",
        "PREMIUM_SETTLEMENT",
        "EXERCISE_SETTLEMENT",
        "ASSIGNMENT_SETTLEMENT",
        "PROVISIONAL_SETTLEMENT",
        "TRUE_UP",
        "PHYSICAL_DELIVERY",
        "INVOICE_SETTLEMENT",
        "TERMINATION_SETTLEMENT",
        "CORRECTION_SETTLEMENT",
    )
    assert tuple(member.name for member in SettlementEvent) == expected


def test_daily_and_final_settlement_are_distinct_from_methods():
    assert SettlementEvent.DAILY_VARIATION != SettlementEvent.FINAL_SETTLEMENT
    assert SettlementEvent.FINAL_SETTLEMENT not in set(SettlementMethod)
    assert SettlementMethod.CASH != SettlementMethod.PHYSICAL
