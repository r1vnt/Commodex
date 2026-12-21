from decimal import Decimal as D
import pytest

pytest.importorskip("hypothesis")
from hypothesis import given, settings, strategies as st

from commodex.instruments.payoffs import VanillaPayoff
from commodex.instruments.payoffs.averaging import compute_weighted_average
from commodex.instruments.payoffs.barrier import UpAndInPayoff, UpAndOutPayoff
from commodex.instruments.payoffs.composition import cap_payoff, floor_payoff, reverse_payoff, scale_payoff
from commodex.instruments.payoffs.fingerprinting import fingerprint_definition
from commodex.instruments.payoffs.linear import FixedPayoff
from commodex.instruments.payoffs.normalisation import normalise_quantity
from commodex.instruments.payoffs.physical import FinalPhysicalPayoff, PhysicalSalePayoff, PhysicalSide, ProvisionalSettlementEntry, TrueUpPhysicalPayoff
from commodex.instruments.payoffs.storage import step_inventory_balance, StorageInventoryState

prices = st.integers(-500, 500).map(D)
positive = st.integers(1, 1000).map(D)
cases = settings(max_examples=30, deadline=None, database=None)


@cases
@given(prices, prices, positive)
def test_intrinsic_and_scaling(s, k, q):
    def value(right, price=s, strike=k):
        return VanillaPayoff(right=right, strike=strike, quantity=q).evaluate({"settlement_price": price}).value

    c, p = value("call"), value("put")
    assert value("call", s+1) >= c >= value("call", strike=k+1)
    assert value("put", s+1) <= p <= value("put", strike=k+1)
    assert c - p == q * (s-k)
    cash = FixedPayoff(payoff_id="cash", amount=s, currency="USD")
    identity = fingerprint_definition(cash)
    assert reverse_payoff(cash).evaluate().value == -s
    assert scale_payoff(cash, q).evaluate().value == s*q
    assert cap_payoff(cash, k).evaluate().value <= k <= floor_payoff(cash, k).evaluate().value
    assert fingerprint_definition(cash) == identity


@cases
@given(prices, prices, positive, positive)
def test_weights_and_dimensions(a, b, x, y):
    avg = compute_weighted_average([a, b], weights=[x, y]).value
    assert min(a, b) <= avg <= max(a, b)
    assert normalise_quantity(x, "kg", target_unit="g").value == 1000*x


@cases
@given(prices, prices)
def test_barrier_partition(first, terminal):
    call = VanillaPayoff(right="call", strike=40, quantity=1000)
    ctx = {"settlement_price": terminal, "path": [first, terminal]}
    terms = dict(currency="USD", underlying_payoff=call, path_key="path", barrier_level=D(90))
    inside = UpAndInPayoff(payoff_id="in", **terms).evaluate(ctx)
    outside = UpAndOutPayoff(payoff_id="out", **terms).evaluate(ctx)
    assert inside.value + outside.value == call.evaluate(ctx).value


@cases
@given(positive, positive)
def test_storage_conservation_replay_and_true_up(stock, movement):
    initial = StorageInventoryState(inventory_level=stock)
    args = dict(q_in=movement, q_out=D(0), max_inventory=D(3000))
    step = step_inventory_balance(initial, **args)
    assert step.inventory_after == stock + movement
    assert step == step_inventory_balance(initial, **args)
    terms = dict(currency="USD", commodity_reference="oil", quantity_unit="bbl")
    sale = PhysicalSalePayoff(payoff_id="sale", quantity=movement, contract_price=D(1), **terms)
    final = FinalPhysicalPayoff(payoff_id="final", underlying_physical=sale, **terms)
    prior = ProvisionalSettlementEntry(settlement_id="prev", recognised_amount=stock, amount_paid=stock)
    correction = TrueUpPhysicalPayoff(payoff_id="tu", final_payoff=final, side=PhysicalSide.SELLER, currency="USD")
    assert correction.evaluate_true_up({"provisional_entries": (prior,)}).obligation_correction + stock == movement


@cases
@given(st.lists(prices, min_size=1, max_size=30), prices, positive)
def test_vectorised_parity(values, strike, q):
    np = pytest.importorskip("numpy")
    from commodex.instruments.payoffs.vectorised import call_payoff
    payoff = VanillaPayoff(right="call", strike=strike, quantity=q)
    expected = [float(payoff.evaluate({"settlement_price": s}).value) for s in values]
    np.testing.assert_allclose(call_payoff(np.array(values, dtype=float), float(strike), float(q)), expected,
                               rtol=1e-12, atol=1e-12)
