"""Tests for cashflow requirements, dependency graphs, obligation grouping and the boundary types facade."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    AmountProvenance,
    CashFlow,
    CashFlowDirection,
    CashFlowMetadata,
    CashFlowStatus,
    CashFlowType,
    ConditionalAmount,
    FormulaAmount,
    KnownAmount,
    PartialAmount,
    PartyReference,
    RevisionLink,
    UnresolvedAmount,
)
from commodex.instruments.cashflows import base, types
from commodex.instruments.cashflows.dependencies import (
    CashFlowDependency,
    CashFlowDependencyKind,
    build_dependency_graph,
    revision_chains,
)
from commodex.instruments.cashflows.exceptions import (
    CashFlowValidationError,
    CircularCashFlowDependencyError,
    DuplicateCashFlowError,
    UnresolvedCashFlowError,
)
from commodex.instruments.cashflows.obligations import (
    cashflows_by_obligation,
    from_core_cash_obligation,
    settlement_obligations_from_cashflows,
    summarise_obligations,
    to_core_cash_obligation,
)
from commodex.instruments.cashflows.requirements import (
    RequirementKind,
    collect_requirements,
    get_cashflow_requirements,
    is_ready,
    missing_requirements,
)
from commodex.instruments.cashflows.resolution import resolve_cashflow_dependencies

SELLER = PartyReference(party_id="SELLER")
BUYER = PartyReference(party_id="BUYER")


def make(cid: str, amount=None, *, pay: date | None = date(2026, 5, 1), parties: bool = True, **kw) -> CashFlow:
    amount = amount if amount is not None else KnownAmount(value=Decimal("100"), currency="USD")
    fields = dict(
        cashflow_id=cid,
        instrument_id="CARGO-1",
        cashflow_type=CashFlowType.FINAL_SETTLEMENT,
        amount=amount,
        currency=amount.currency,
        direction=CashFlowDirection.RECEIVE,
        payment_date=pay,
        payer=BUYER if parties else None,
        receiver=SELLER if parties else None,
    )
    fields.update(kw)
    return CashFlow(**fields)


def test_types_facade_reexports_same_objects() -> None:
    assert types.CashFlow is base.CashFlow
    assert all(hasattr(types, name) for name in types.__all__)


class TestRequirements:
    def test_amount_driven_requirements(self) -> None:
        formula = make("F", FormulaAmount(currency="USD", formula="qty * px", outstanding_inputs=("px:BRENT:2026-05",)))
        cond = make("C", ConditionalAmount(
            currency="USD",
            condition_expression="quality < spec",
            if_true_amount=UnresolvedAmount(currency="USD", outstanding_inputs=("penalty_rate",)),
        ))
        partial = make("P", PartialAmount(currency="USD", known_value=Decimal("50"), unresolved_component_ids=("freight",)))
        bare = make("U", UnresolvedAmount(currency="USD"), pay=None)

        kinds = {(r.kind, r.input_name, r.required) for r in get_cashflow_requirements(formula)}
        assert kinds == {(RequirementKind.INPUT, "px:BRENT:2026-05", True), (RequirementKind.FORMULA, "formula:F", True)}

        cond_reqs = {r.input_name: r.required for r in get_cashflow_requirements(cond)}
        assert cond_reqs == {"condition:C": True, "penalty_rate": False}

        assert [r.input_name for r in get_cashflow_requirements(partial)] == ["component:freight"]
        assert {r.kind for r in get_cashflow_requirements(bare)} == {RequirementKind.AMOUNT, RequirementKind.PAYMENT_DATE}

    def test_parties_fx_and_readiness(self) -> None:
        cf = make("K", parties=False)
        assert is_ready(cf)
        assert not is_ready(cf, require_parties=True)
        names = {r.input_name for r in get_cashflow_requirements(cf, require_parties=True, settlement_currency="EUR")}
        assert names == {"payer:K", "receiver:K", "fx:USD/EUR"}

    def test_collect_merges_and_missing_filters(self) -> None:
        a = make("A", UnresolvedAmount(currency="USD", outstanding_inputs=("px",)))
        b = make("B", UnresolvedAmount(currency="USD", outstanding_inputs=("px", "qty")))
        merged = collect_requirements([a, b])
        assert [(r.input_name, r.cashflow_ids) for r in merged] == [("px", ("A", "B")), ("qty", ("B",))]
        assert [r.input_name for r in missing_requirements([a, b], {"px": Decimal("80")})] == ["qty"]
        with pytest.raises(TypeError):
            missing_requirements([a], "px")


class TestDependencies:
    def test_edges_from_revisions_inputs_and_declared(self) -> None:
        pre = make("PREPAY")
        final = make(
            "FINAL",
            KnownAmount(value=Decimal("40"), currency="USD", provenance=AmountProvenance(input_references=("PREPAY", "px:X"))),
        )
        revised = pre.with_revision(new_cashflow_id="PREPAY-2")
        fee = make("FEE")
        graph = build_dependency_graph(
            [final, pre, revised, fee], declared=[CashFlowDependency("FEE", "FINAL")],
        )
        assert graph.prerequisites("FINAL") == ("PREPAY",)
        assert graph.prerequisites("PREPAY-2") == ("PREPAY",)
        assert {e.kind for e in graph.edges} == set(CashFlowDependencyKind)
        order = graph.order()
        assert order.index("PREPAY") < order.index("FINAL") < order.index("FEE")
        assert graph.roots == ("PREPAY",)
        assert graph.affected_by(["PREPAY"]) == tuple(c for c in order if c in {"FINAL", "PREPAY-2", "FEE"})
        assert dict(graph.to_resolution_dependencies())["FEE"] == ("FINAL",)

    def test_external_links_cycles_and_duplicates(self) -> None:
        orphan = make("B", metadata=CashFlowMetadata(revision=RevisionLink(prior_cashflow_id="GONE")))
        graph = build_dependency_graph([orphan])
        assert graph.edges == () and graph.external[0].prerequisite_id == "GONE"

        with pytest.raises(CircularCashFlowDependencyError):
            build_dependency_graph(
                [make("X"), make("Y")],
                declared=[CashFlowDependency("X", "Y"), CashFlowDependency("Y", "X")],
            )
        with pytest.raises(CircularCashFlowDependencyError):
            CashFlowDependency("X", "X")
        with pytest.raises(DuplicateCashFlowError):
            build_dependency_graph([make("X"), make("X")])

    def test_feeds_resolution(self) -> None:
        pre = make("PRE")
        final = make("FIN", UnresolvedAmount(currency="USD"))
        graph = build_dependency_graph([final, pre], declared=[CashFlowDependency("FIN", "PRE")])
        result = resolve_cashflow_dependencies(
            [final, pre],
            dependencies=graph.to_resolution_dependencies(),
            amount_resolvers={"FIN": lambda cf, done: done["PRE"].amount.value - Decimal("30")},
        )
        resolved = {c.cashflow_id: c for c in result.ordered_cashflows}
        assert resolved["FIN"].amount.value == Decimal("70")

    def test_revision_chains(self) -> None:
        a1 = make("A1")
        a2 = a1.with_revision(new_cashflow_id="A2")
        a3 = a2.with_revision(new_cashflow_id="A3")
        chains = revision_chains([a3, make("B"), a1, a2])
        assert [[c.cashflow_id for c in chain] for chain in chains] == [["A1", "A2", "A3"], ["B"]]
        fork = a1.with_revision(new_cashflow_id="A2-ALT")
        with pytest.raises(CircularCashFlowDependencyError):
            revision_chains([a1, a2, fork])


@dataclass(frozen=True)
class _Convention:
    convention_id: str = "CASH.FINAL"
    version: str = "1"


class TestObligations:
    def test_grouping_and_summary(self) -> None:
        flows = [
            make("PROV", obligation_id="OB-1"),
            make("ADJ", KnownAmount(value=Decimal("15"), currency="USD"), obligation_id="OB-1",
                 direction=CashFlowDirection.PAY, payer=SELLER, receiver=BUYER, payment_date=date(2026, 6, 1)),
            make("TRUE", UnresolvedAmount(currency="USD"), obligation_id="OB-1"),
            make("LOOSE"),
        ]
        groups = cashflows_by_obligation(flows)
        assert list(groups) == ["OB-1", "unassigned"]
        [ob1, loose] = summarise_obligations(flows, perspective_party=SELLER)
        assert ob1.net_amount == Decimal("85")
        assert ob1.unresolved_ids == ("TRUE",) and not ob1.is_fully_determined
        assert (ob1.first_payment_date, ob1.last_payment_date) == (date(2026, 5, 1), date(2026, 6, 1))
        assert loose.obligation_key == "unassigned" and not loose.is_settled

    def test_settlement_obligations_gross_by_direction(self) -> None:
        flows = [
            make("A", obligation_id="OB-1"),
            make("B", KnownAmount(value=Decimal("20"), currency="USD"), obligation_id="OB-1", payment_date=date(2026, 4, 1)),
            make("C", KnownAmount(value=Decimal("15"), currency="USD"), obligation_id="OB-1",
                 direction=CashFlowDirection.PAY, payer=SELLER, receiver=BUYER),
            make("D"),
            make("PAID", obligation_id="OB-2", status=CashFlowStatus.SETTLED),
        ]
        obs = settlement_obligations_from_cashflows(flows)
        by_key = {o.obligation_key: o for o in obs}
        buyer_pays = by_key["OB-1:USD:BUYER->SELLER"]
        assert buyer_pays.due_amount == Decimal("120") and buyer_pays.due_date == date(2026, 4, 1)
        assert buyer_pays.cashflow_id is None
        assert by_key["OB-1:USD:SELLER->BUYER"].due_amount == Decimal("15")
        assert by_key["cashflow:D:USD:BUYER->SELLER"].cashflow_id == "D"
        assert len(obs) == 3

        with pytest.raises(UnresolvedCashFlowError):
            settlement_obligations_from_cashflows([make("U", UnresolvedAmount(currency="USD"))])
        with pytest.raises(CashFlowValidationError):
            settlement_obligations_from_cashflows([make("N", parties=False)])

    def test_core_bridge_round_trip(self) -> None:
        cf = make("CF-9", obligation_id="OB-9")
        core = to_core_cash_obligation(cf, convention=_Convention())
        assert (core.obligation_id, core.contract_id, core.payer_id, core.amount) == ("OB-9", "CARGO-1", "BUYER", Decimal("100"))

        back = from_core_cash_obligation(core, perspective_party=SELLER)
        assert back.direction is CashFlowDirection.RECEIVE and back.amount.value == Decimal("100")
        assert from_core_cash_obligation(core, perspective_party="BUYER").direction is CashFlowDirection.PAY
        with pytest.raises(CashFlowValidationError):
            from_core_cash_obligation(core, perspective_party="SOMEONE")
        with pytest.raises(CashFlowValidationError):
            to_core_cash_obligation(replace(cf, payment_date=None), convention=_Convention())
