from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions.exceptions import ConventionSerialisationError, ConventionValidationError
from commodex.core.conventions.settlement import (
    CashObligation,
    IssueSeverity,
    NettingConvention,
    PhysicalObligation,
    SettlementAdjustment,
    SettlementConvention,
    SettlementCurrencyRule,
    SettlementElection,
    SettlementInstruction,
    SettlementPeriod,
    SettlementPriceRule,
    SettlementQuantityRule,
    SettlementResult,
    SettlementSerialisationError,
    SettlementValidationError,
    check_convention,
    check_result,
    validate_convention,
    validate_obligations,
    validate_result,
)
from commodex.core.conventions.settlement import serialisation as ser
from commodex.core.conventions.types import ConventionSpec

DUE = date(2026, 1, 5)
JAN = SettlementPeriod(date(2026, 1, 1), date(2026, 2, 1))
CASH = CashObligation("c1", "C1", "A", "B", DUE, "SET", "1", Decimal("10.50"), "USD")
PHYS = PhysicalObligation("p1", "C1", "B", "A", DUE, "SET", "1", Decimal(100), "bbl", "WTI", "Cushing", JAN)


def _codes(issues):
    return {i.code for i in issues}


# -- conventions ------------------------------------------------------------------


def test_clean_convention_has_no_issues():
    conv = SettlementConvention(
        "SET", "1", "cash",
        price_rule=SettlementPriceRule("benchmark", currency="USD"),
        currency_rule=SettlementCurrencyRule("USD"),
    )
    assert validate_convention(conv) == ()
    check_convention(conv)


def test_convention_rule_conflicts():
    conv = SettlementConvention(
        "BAD", "1", "net_cash", event="true_up",
        price_rule=SettlementPriceRule("benchmark", currency="EUR", calendar_id="ICE"),
        currency_rule=SettlementCurrencyRule("USD", quote_currency="GBP"),
        calendar_id="NYSE",
    )
    issues = validate_convention(conv)
    assert _codes(issues) == {
        "net_without_permission", "provisional_not_allowed", "fx_reference_missing",
        "price_currency_mismatch", "calendar_mismatch",
    }
    assert {i.severity for i in issues if i.code == "calendar_mismatch"} == {IssueSeverity.WARNING}
    with pytest.raises(SettlementValidationError) as info:
        check_convention(conv)
    assert isinstance(info.value, ConventionValidationError) and len(info.value.issues) == 5

    physical = SettlementConvention("PHY", "1", "physical")
    assert [i.severity for i in validate_convention(physical)] == [IssueSeverity.WARNING]
    check_convention(physical)  # warnings alone do not raise
    ok = SettlementConvention("PHY", "2", "physical", quantity_rule=SettlementQuantityRule("bbl"))
    assert validate_convention(ok) == ()


# -- results ----------------------------------------------------------------------


def test_coherent_result_passes():
    ins = SettlementInstruction("i1", "c1", "C1", "cash", "final_settlement", DUE, "A", "B", "SET", "1")
    result = SettlementResult("SET", "1", "final_settlement", "hybrid", DUE,
                              obligations=(CASH, PHYS), instructions=(ins,))
    assert validate_result(result) == ()
    check_result(result)


def test_result_inconsistencies():
    dup = CashObligation("c1", "C1", "A", "A", date(2026, 1, 1), "OTHER", "9", Decimal(1), "USD")
    ins = SettlementInstruction("i1", "missing", "C1", "cash", "final_settlement", DUE, "A", "B", "X", "1")
    adj = SettlementAdjustment("a1", "correction", amount=Decimal(1), currency="USD",
                               reference_obligation_id="earlier-settlement")
    result = SettlementResult(
        "SET", "1", "provisional_settlement", "cash", DUE,
        obligations=(CASH, PHYS, dup), instructions=(ins,), adjustments=(adj,),
    )
    issues = validate_result(result)
    assert _codes(issues) == {
        "duplicate_obligation_id", "self_settlement", "foreign_obligation", "due_before_settlement",
        "physical_in_cash_settlement", "dangling_instruction", "foreign_instruction",
        "external_adjustment_target", "provisional_flag",
    }
    warnings = {i.code for i in issues if not i.is_error}
    assert warnings == {"due_before_settlement", "external_adjustment_target"}
    with pytest.raises(SettlementValidationError):
        check_result(result)

    election = SettlementElection("e1", "C1", "A", "cash", DUE)
    optional = SettlementResult("SET", "1", "final_settlement", "optional", DUE, election=election)
    assert _codes(validate_result(optional)) == {"unresolved_election"}
    assert _codes(validate_obligations([CASH, CASH])) == {"duplicate_obligation_id"}
    with pytest.raises(TypeError):
        validate_result(CASH)  # type: ignore[arg-type]


# -- serialisation ------------------------------------------------------------------


def test_round_trips_and_type_checks():
    result = SettlementResult("SET", "1", "final_settlement", "hybrid", DUE, obligations=(CASH, PHYS))
    assert ser.from_dict(ser.to_dict(result), expected=SettlementResult) == result
    assert ser.from_json(ser.to_json(NettingConvention("N", "1"))) == NettingConvention("N", "1")
    with pytest.raises(SettlementSerialisationError, match="Expected SettlementResult"):
        ser.from_dict(ser.to_dict(CASH), expected=SettlementResult)
    with pytest.raises(SettlementSerialisationError, match="not a settlement record"):
        ser.to_dict(ConventionSpec("X", "day_count", "1"))
    from commodex.core.conventions import serialisation as package_codec
    foreign = package_codec.to_dict(ConventionSpec("X", "day_count", "1"))
    with pytest.raises(SettlementSerialisationError, match="decoded to ConventionSpec"):
        ser.from_dict(foreign)
    assert issubclass(SettlementSerialisationError, ConventionSerialisationError)


def test_obligation_ledger_and_fingerprints():
    text = ser.obligations_to_jsonl([CASH, PHYS])
    assert len(text.strip().splitlines()) == 2
    assert ser.obligations_from_jsonl(text) == (CASH, PHYS)
    with pytest.raises(TypeError):
        ser.obligations_to_jsonl([object()])  # type: ignore[list-item]

    assert ser.fingerprint(CASH).startswith("sha256:")
    same = CashObligation("c1", "C1", "A", "B", DUE, "SET", "1", Decimal("10.50"), "USD")
    assert ser.fingerprint(same) == ser.fingerprint(CASH) != ser.fingerprint(PHYS)
