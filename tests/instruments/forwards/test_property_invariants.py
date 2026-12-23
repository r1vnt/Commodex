"""Property-based invariants of the forwards package.

Hypothesis runs derandomised (a fixed seed derived from each test), so every
run explores the same examples: the suite stays deterministic.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal as D

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as hs

from commodex.instruments.forwards import ForwardContext, ForwardDeliveryTerms
from commodex.instruments.forwards import batch as b
from commodex.instruments.forwards import fingerprinting as fp
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards import serialisation as ser
from commodex.instruments.forwards.contracts import PriceFixing
from commodex.instruments.forwards.factory import ForwardFactory
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.forwards.quantities.allocation import allocate
from commodex.instruments.forwards.references import PartyReference
from commodex.instruments.forwards.resolution import ResolutionInputs, resolve_forward
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
)

PROPERTY = settings(derandomize=True, max_examples=40, deadline=None,
                    suppress_health_check=(HealthCheck.too_slow,))
TRADE = date(2027, 1, 4)
LATE = ForwardContext(as_of=datetime(2027, 6, 1, tzinfo=UTC))
PARTIES = {"buyer": PartyReference(party_id="BUYER"), "seller": PartyReference(party_id="SELLER"),
           "payment_date": date(2027, 5, 10)}
USD_BBL = {"currency": "USD", "quotation_unit": "USD/bbl"}

prices = hs.decimals(min_value=D(-50), max_value=D(500), places=2, allow_nan=False, allow_infinity=False)
quantities = hs.integers(min_value=1, max_value=2_000_000)
directions = hs.sampled_from(("buy", "sell"))


def fixing(name, day):
    return PriceFixing(name=name, reference=ObservableReference(observable_id=f"SYNTHETIC.{name}"),
                       key=ObservationKey(observation_date=day))


def observed(fix, value):
    return Observation(observation_id=fix.name, observable_reference=fix.reference, observation_key=fix.key,
                       value=ObservationValue(value_type="decimal", value=D(value), unit="USD/bbl", currency="USD"),
                       published_at=datetime.combine(fix.key.observation_date + timedelta(days=1), time(), UTC),
                       status="final")


def definition(iid, quantity, **terms):
    return {"instrument_id": iid, "trade_date": TRADE, "commodity": "OIL", "specification": "SYNTHETIC.OIL",
            "quantity": (quantity, "bbl"), "maturity_date": date(2027, 4, 30), **terms}


FINAL = fixing("FINAL", date(2027, 4, 30))


def cash(direction, quantity, strike):
    return ForwardFactory.cash_settled(direction=direction, reference=p.indexed_price(FINAL, **USD_BBL),
                                       **definition("CASH", quantity, pricing=p.fixed_price(strike, **USD_BBL)))


def physical(direction, quantity, price):
    return ForwardFactory.deliverable(direction=direction, **definition(
        "PHYS", quantity, pricing=p.fixed_price(price, **USD_BBL),
        delivery=ForwardDeliveryTerms(delivery_start=date(2027, 4, 1), delivery_end=date(2027, 4, 30))))


@PROPERTY
@given(quantity=quantities, strike=prices, settlement=prices)
def test_cash_settlement_is_exact_and_antisymmetric(quantity, strike, settlement) -> None:
    inputs = ResolutionInputs(observations=(observed(FINAL, settlement),), **PARTIES)
    long = resolve_forward(cash("buy", quantity, strike), LATE, inputs).settlement.balance
    short = resolve_forward(cash("sell", quantity, strike), LATE, inputs).settlement.balance
    assert long.amount == quantity * (settlement - strike)  # C = Q (S - K), no floating point
    assert short.amount == -long.amount


@PROPERTY
@given(quantity=quantities, price=prices, direction=directions)
def test_physical_consideration_and_cashflow_agree(quantity, price, direction) -> None:
    result = resolve_forward(physical(direction, quantity, price), LATE, ResolutionInputs(**PARTIES))
    sign = -1 if direction == "buy" else 1
    assert result.settlement.balance.amount == sign * quantity * price
    assert result.obligations[0].quantity.quantity == quantity  # the delivery obligation never changes sign
    flows = result.cashflows.items
    assert sum(f.amount.value for f in flows) == abs(quantity * price)
    (consideration,) = [x for x in result.exposures if x.exposure_type == "currency"]
    assert consideration.amount.amount == quantity * price  # owed by the buyer; negative prices reverse it
    assert consideration.signed_amount.amount == sign * quantity * price


@PROPERTY
@given(values=hs.lists(prices, min_size=2, max_size=6), missing=hs.data())
def test_average_price_is_the_mean_and_missing_fixings_are_never_invented(values, missing) -> None:
    fixings = tuple(fixing(f"AVG{i}", date(2027, 4, 1) + timedelta(days=i)) for i in range(len(values)))
    contract = ForwardFactory.average_price(fixings=fixings, direction="buy", contract_price=0, **USD_BBL,
                                            **definition("AVG", 1000))
    records = [observed(f, v) for f, v in zip(fixings, values, strict=True)]
    full = resolve_forward(contract, LATE, ResolutionInputs(observations=tuple(records), **PARTIES))
    mean = sum(values) / len(values)
    assert full.pricing.settlement_price == mean and min(values) <= mean <= max(values)
    dropped = missing.draw(hs.integers(min_value=0, max_value=len(values) - 1))
    partial = resolve_forward(contract, LATE, ResolutionInputs(
        observations=tuple(r for i, r in enumerate(records) if i != dropped), **PARTIES))
    assert partial.settlement.balance is None and partial.cashflows.items == ()
    assert fixings[dropped].name in partial.pricing.pending_fixings


@PROPERTY
@given(total=hs.integers(min_value=1, max_value=10_000_000),
       weights=hs.lists(hs.integers(min_value=1, max_value=1000), min_size=1, max_size=12),
       rounded=hs.booleans())
def test_allocation_preserves_the_parent_quantity(total, weights, rounded) -> None:
    keys = {f"K{i}": w for i, w in enumerate(weights)}
    split = allocate(QuantityAmount(total, "bbl"), keys, quantum=1 if rounded else None)
    assert sum((s.amount for s in split.shares), QuantityAmount.zero("bbl")) == QuantityAmount(total, "bbl")
    if rounded:
        assert all(s.amount.magnitude == int(s.amount.magnitude) for s in split.shares)


@PROPERTY
@given(quantity=quantities, price=prices, direction=directions)
def test_serialisation_round_trips_and_fingerprints_are_stable(quantity, price, direction) -> None:
    contract = physical(direction, quantity, price)
    text = ser.to_json(contract)
    assert ser.from_json(text) == contract and ser.to_json(ser.from_json(text)) == text
    assert fp.fingerprint_forward(contract) == fp.fingerprint_forward(physical(direction, quantity, price))
    other = "sell" if direction == "buy" else "buy"
    assert fp.economic_identity(contract) != fp.economic_identity(physical(other, quantity, price))


GROUPS = (("bbl", "gallon_petroleum", "meter ** 3"), ("megawatt_hour", "MMBtu_it", "gigajoule"),
          ("metric_ton", "kg"))
PAIRS = [(x, y) for group in GROUPS for x in group for y in group if x != y]


@settings(derandomize=True, max_examples=60, deadline=None)
@given(pair=hs.sampled_from(PAIRS))
def test_unit_conversions_round_trip_exactly(pair) -> None:
    source, target = pair
    assert b.exact_factor(source, target) * b.exact_factor(target, source) == 1


@settings(derandomize=True, max_examples=15, deadline=None)
@given(specs=hs.lists(hs.tuples(directions, quantities, prices), min_size=1, max_size=5))
def test_batch_resolution_equals_independent_resolution(specs) -> None:
    sources = [physical(d, q_, k) for d, q_, k in specs]
    inputs = ResolutionInputs(**PARTIES)
    items = b.resolve_forwards(sources, LATE, inputs=inputs, workers=2, chunk_size=2)
    for item, source in zip(items, sources, strict=True):
        assert fp.fingerprint_result(item.result) == fp.fingerprint_result(resolve_forward(source, LATE, inputs))
