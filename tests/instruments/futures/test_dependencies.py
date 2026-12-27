"""The contract's own dependencies, on the shared Base dependency graph."""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import commodex.instruments.futures as fu
import commodex.instruments.futures.contracts as fc
from commodex.instruments.observables.types import CommodityReference

# Loaded under its own name: the swaps tests have a module called test_contracts too.
_spec = importlib.util.spec_from_file_location("futures_test_contracts", Path(__file__).with_name("test_contracts.py"))
_contracts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_contracts)
COMMON, crude_economics, listed, spec = _contracts.COMMON, _contracts.crude_economics, _contracts.listed, _contracts.spec


def test_contractual_dependencies_name_the_pinned_contract_not_a_chain_position() -> None:
    from commodex.instruments.futures.dependencies import (
        contractual_dependencies,
        future_dependencies,
    )

    mini = fc.cash_settled_product(product_id="QM", specification=spec("WTI.MINI"),
                                   commodity=CommodityReference(commodity_id="WTI"),
                                   economics=crude_economics(500, "mini"), reference_product="CL", **COMMON)
    may = listed(mini, fu.FuturesMaturity.monthly(2027, 5), LTD=date(2027, 4, 20))
    found = {d.dependency_type: d for d in contractual_dependencies(may) if d.dependency_type == "underlying"}
    assert found["underlying"].target_id == "CL-2027-05"
    assert "final settlement of CL 2027-05" in found["underlying"].description
    ids = [d.dependency_id for d in contractual_dependencies(may)]
    assert len(ids) == len(set(ids)) and "specification:QM" in ids
    assert isinstance(future_dependencies(may), tuple)
