from datetime import date, datetime
from decimal import Decimal

import pytest

from commodex.core.conventions.settlement import (
    Direction,
    NettingConvention,
    ObligationSource,
    SettlementConvention,
    SettlementConventionProvider,
    SettlementConventionRegistry,
    SettlementEvaluator,
    SettlementResult,
    VersionedSettlementConvention,
    default_obligation_id,
    evaluate_cash_settlement,
    resolve_direction,
)
from commodex.core.conventions.settlement import base


def test_coercion_helpers_match_types_semantics():
    assert base.require_text("  x ", "n") == "x"
    with pytest.raises(ValueError):
        base.require_text("  ", "n")
    with pytest.raises(TypeError):
        base.require_text(1, "n")
    assert base.optional_text(None, "n") is None
    with pytest.raises(TypeError):
        base.exact_date(datetime(2026, 1, 1), "d")
    assert base.optional_date(None, "d") is None
    with pytest.raises(TypeError):
        base.exact_bool(1, "b")
    with pytest.raises(TypeError):
        base.exact_int(True, "i")
    with pytest.raises(ValueError):
        base.exact_int(-1, "i", allow_negative=False)
    assert base.finite_decimal(3, "x") == Decimal(3)
    with pytest.raises(TypeError):
        base.finite_decimal(1.5, "x")
    with pytest.raises(ValueError):
        base.finite_decimal(Decimal("NaN"), "x")
    with pytest.raises(ValueError):
        base.finite_decimal(0, "x", allow_zero=False)
    frozen = base.freeze_mapping({"a": [1, 2]})
    with pytest.raises(TypeError):
        frozen["b"] = 1  # type: ignore[index]


def test_resolve_direction():
    assert resolve_direction(Decimal("5"), positive_payer="CPTY", positive_receiver="HOLDER") == \
        Direction("CPTY", "HOLDER", Decimal("5"))
    assert resolve_direction(-5, positive_payer="CPTY", positive_receiver="HOLDER") == \
        Direction("HOLDER", "CPTY", Decimal(5))
    assert resolve_direction(0, positive_payer="A", positive_receiver="B").magnitude == 0
    with pytest.raises(ValueError, match="differ"):
        resolve_direction(1, positive_payer="A", positive_receiver="A")


def test_default_obligation_id_matches_evaluator_format():
    assert default_obligation_id("C1", "final_settlement", date(2026, 1, 5), "cash") == \
        "C1:final_settlement:2026-01-05:cash"
    with pytest.raises(ValueError):
        default_obligation_id("C1", "not_an_event", date(2026, 1, 5), "cash")


def test_protocols_are_satisfied_by_package_types():
    assert isinstance(SettlementConvention("S", "1", "cash"), VersionedSettlementConvention)
    assert isinstance(NettingConvention("N", "1"), VersionedSettlementConvention)
    assert not isinstance(object(), VersionedSettlementConvention)
    assert isinstance(evaluate_cash_settlement, SettlementEvaluator)
    result = SettlementResult("S", "1", "final_settlement", "cash", date(2026, 1, 5))
    assert isinstance(result, ObligationSource)
    assert isinstance(SettlementConventionRegistry(), SettlementConventionProvider)
