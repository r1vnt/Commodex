"""Section 13: multi-leg and packaged forwards."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.instruments.base.references import GradeReference, LocationReference
from commodex.instruments.cashflows.aggregation import NettingAgreementRule, NettingType
from commodex.instruments.cashflows.money import Money
from commodex.instruments.forwards import (
    CommodityReference,
    ForwardContext,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardValidationError,
    SpecificationReference,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards import structures as st
from commodex.instruments.forwards.quantities import QuantityAmount, QuantityConversion
from commodex.instruments.forwards.references import PartyReference
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
)

TRADE = date(2027, 1, 4)
NOW = datetime(2027, 3, 1, tzinfo=UTC)
DAY = timedelta(days=1)
MERCHANT = PartyReference(party_id="MERCHANT", role="merchant")
MINE = PartyReference(party_id="MINE", role="supplier")
MILL = PartyReference(party_id="MILL", role="customer")
BANK = PartyReference(party_id="BANK", role="dealer")


def instrument(instrument_id, *, price=70, quantity=10000, unit="bbl", commodity="OIL", start=date(2027, 3, 1),
               end=date(2027, 3, 31), location=None, grade=None, spec="OIL-SPEC", method="physical", version=1,
               payment_dates=()):
    from commodex.instruments.forwards.periods import ForwardPeriods

    return ForwardInstrument(
        instrument_id=instrument_id, commodity=CommodityReference(commodity_id=commodity),
        specification=SpecificationReference(specification_id=spec), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=unit),
        pricing_terms=p.fixed_price(price, currency="USD", quotation_unit=f"USD/{unit}"),
        delivery_terms=ForwardDeliveryTerms(delivery_start=start, delivery_end=end,
                                            location_reference=LocationReference(location_id=location)
                                            if location else None,
                                            grade_reference=GradeReference(grade_id=grade) if grade else None),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency="USD"),
        maturity_date=end, version=version, periods=ForwardPeriods(payment_dates=payment_dates),
    )


def leg(leg_id, direction="buy", *, buyer=MERCHANT, seller=BANK, role="leg", conversion=None, credit=None, **terms):
    definition = instrument(leg_id, **terms)
    return st.StructureLeg(leg_id=leg_id, contract=c.deliverable(definition, direction=direction), buyer=buyer,
                           seller=seller, role=role, conversion=conversion, credit_reference=credit)


# --------------------------------------------------------------------------- 13.1 back-to-back


class TestBackToBack:
    def pair(self, sale_terms=None, **options):
        purchase = leg("BUY-1", "buy", buyer=MERCHANT, seller=MINE, price=200, unit="t", commodity="ORE",
                       credit="LC-001")
        sale = leg("SELL-1", "sell", buyer=MILL, seller=MERCHANT, price=210, unit="t", commodity="ORE",
                   credit="OPEN-ACCOUNT", **(sale_terms or {}))
        return st.back_to_back("B2B", purchase, sale, link_reference="merchant file 2027-014", **options)

    def test_contracted_margin_from_the_example(self) -> None:
        margin = st.contracted_margin(self.pair())
        assert margin.matched_quantity.magnitude == 10000
        assert margin.amount == Money(amount=100000, currency="USD")

    def test_legs_stay_independent_and_differences_are_listed(self) -> None:
        structure = self.pair({"start": date(2027, 4, 1), "end": date(2027, 4, 30), "grade": "62FE"})
        purchase, sale = structure.legs
        assert (purchase.role, sale.role) == ("purchase", "sale")
        assert purchase.counterparty == MINE and sale.counterparty == MILL
        diff = st.differences(structure)
        for name in ("counterparty", "delivery_period", "grade", "credit_arrangement", "pricing", "netting"):
            assert name in diff
        assert "quantity" not in diff  # matching quantity, but still not the same commitment
        link, = st.links_of(structure, "BUY-1")
        assert link.relation == "back_to_back" and link.reference == "merchant file 2027-014"
        with pytest.raises(ForwardValidationError, match="no package settlement"):
            structure.settle_package(())

    def test_margin_is_not_stated_when_it_depends_on_more_than_the_contracts(self) -> None:
        floating = self.pair()
        sale = floating.leg("SELL-1")
        indexed = c.deliverable(replace(sale.instrument, pricing_terms=p.indexed_price(
            c.PriceFixing(name="IDX", reference=ObservableReference(observable_id="IDX"),
                          key=ObservationKey(observation_date=date(2027, 3, 31))),
            currency="USD", quotation_unit="USD/t")), direction="sell")
        changed = st.back_to_back("B2B", floating.leg("BUY-1"), replace(sale, contract=indexed),
                                  link_reference="x")
        assert st.contracted_margin(changed).amount is None
        with pytest.raises(ForwardValidationError, match="same merchant"):
            st.back_to_back("X", floating.leg("BUY-1"), replace(sale, seller=BANK), link_reference="x")


class TestTradeChain:
    TRADER = PartyReference(party_id="TRADER", role="intermediary")

    def chain_legs(self):
        common = {"unit": "t", "commodity": "ORE"}
        return [leg("C1", buyer=MERCHANT, seller=MINE, price=200, **common),
                leg("C2", buyer=self.TRADER, seller=MERCHANT, price=205, **common),
                leg("C3", buyer=MILL, seller=self.TRADER, price=212, start=date(2027, 3, 10), **common)]

    def test_each_intermediary_has_its_own_purchase_sale_and_margin(self) -> None:
        chain = st.trade_chain("STRING", self.chain_legs(), link_reference="string 2027-03")
        parties = [party.party_id for party, _, _ in st.intermediaries(chain)]
        assert parties == ["MERCHANT", "TRADER"]
        margins = st.chain_margins(chain)
        assert margins["MERCHANT"].amount == Money(amount=50000, currency="USD")
        assert margins["TRADER"].amount == Money(amount=70000, currency="USD")
        assert [link.relation for link in st.links_of(chain, "C2")] == ["chain", "chain"]
        # each contract keeps its own delivery timing and counterparties
        assert chain.leg("C3").delivery_period != chain.leg("C2").delivery_period

    def test_chain_must_be_continuous(self) -> None:
        first, second, third = self.chain_legs()
        with pytest.raises(ForwardValidationError, match="sold by the buyer"):
            st.trade_chain("BROKEN", [first, third], link_reference="x")
        loop = replace(third, buyer=MERCHANT)
        with pytest.raises(ForwardValidationError, match="appears twice"):
            st.trade_chain("LOOP", [first, second, loop], link_reference="x")


# --------------------------------------------------------------------------- spreads and packages


class TestSpreads:
    def test_calendar_spread_needs_different_periods(self) -> None:
        march, april = leg("MAR", "buy"), leg("APR", "sell", start=date(2027, 4, 1), end=date(2027, 4, 30))
        spread = st.calendar_spread("CAL", [march, april], common_unit="bbl")
        assert spread.kind == "calendar_spread" and spread.net_quantity().magnitude == 0
        with pytest.raises(ForwardValidationError, match="delivery period"):
            st.calendar_spread("CAL", [march, leg("MAR2", "sell")])

    def test_location_and_quality_spreads(self) -> None:
        rotterdam, houston = leg("ARA", "buy", location="ARA"), leg("USGC", "sell", location="USGC")
        assert st.location_spread("LOC", [rotterdam, houston]).kind == "location_spread"
        with pytest.raises(ForwardValidationError, match="related"):
            st.location_spread("LOC", [rotterdam, leg("GAS", "sell", location="USGC", commodity="GASOIL")])
        related = st.location_spread("LOC", [rotterdam, leg("GAS", "sell", location="USGC", commodity="GASOIL")],
                                     related_commodities=("OIL", "GASOIL"))
        assert related.attributes["related_commodities"] == ("GASOIL", "OIL")
        sweet, sour = leg("SWEET", "buy", grade="SWEET"), leg("SOUR", "sell", grade="SOUR")
        assert st.quality_spread("Q", [sweet, sour]).kind == "quality_spread"
        with pytest.raises(ForwardValidationError, match="grade"):
            st.quality_spread("Q", [sweet, leg("SWEET2", "sell", grade="SWEET")])

    def test_intercommodity_spread_converts_only_with_agreed_factors(self) -> None:
        crude = leg("CRUDE", "buy", quantity=73300, unit="bbl")
        product = leg("DIESEL", "sell", quantity=10000, unit="t", commodity="DIESEL",
                      conversion=QuantityConversion("t", "bbl", Decimal("7.33"), "agreed density"))
        with pytest.raises(ForwardValidationError, match="common unit"):
            st.intercommodity_spread("CRACK", [crude, leg("DIESEL", "sell", unit="t", commodity="DIESEL")])
        crack = st.intercommodity_spread("CRACK", [crude, product], common_unit="bbl")
        assert crack.net_quantity().magnitude == 0
        with pytest.raises(ForwardValidationError, match="agreed conversion"):
            st.intercommodity_spread("CRACK", [crude, replace(product, conversion=None)], common_unit="bbl")

    def test_basis_package_roles(self) -> None:
        outright, basis = leg("OUT", "buy", role="outright"), leg("BAS", "sell", role="basis", location="USGC")
        package = st.basis_package("BASIS", [outright, basis])
        assert package.legs_with_role("basis") == (basis,)
        with pytest.raises(ForwardValidationError, match="exactly one outright"):
            st.basis_package("BASIS", [replace(outright, role="basis"), basis])


class TestPeriodPackages:
    def test_strip_requires_consecutive_periods(self) -> None:
        months = [leg("MAR"), leg("APR", start=date(2027, 4, 1), end=date(2027, 4, 30)),
                  leg("MAY", start=date(2027, 5, 1), end=date(2027, 5, 31))]
        strip = st.strip_structure("Q2", reversed(months))
        assert [x.leg_id for x in strip.legs] == ["MAR", "APR", "MAY"]
        with pytest.raises(ForwardValidationError, match="consecutive"):
            st.strip_structure("GAP", [months[0], months[2]])
        assert st.strip_structure("GAP", [months[0], months[2]], allow_gaps=True).kind == "strip"
        definitions = st.ForwardStrip(strip_id="Q2", forwards=tuple(m.instrument for m in months))
        view = st.strip_from_definitions(definitions, direction="buy", buyer=MERCHANT, seller=BANK)
        assert len(view.legs) == 3 and view.legs[0].contract.direction == "buy"

    def test_block_allows_gaps_but_not_overlaps(self) -> None:
        weeks = [leg("W1", start=date(2027, 3, 1), end=date(2027, 3, 5)),
                 leg("W2", start=date(2027, 3, 8), end=date(2027, 3, 12))]
        block = st.block("WEEKDAYS", weeks)
        (first_start, first_end), _ = st.block_intervals(block)
        assert first_end - first_start == 5 * DAY
        with pytest.raises(ForwardValidationError, match="overlap"):
            st.block("BAD", [weeks[0], leg("W1B", start=date(2027, 3, 5), end=date(2027, 3, 9))])

    def test_seasonal_package_checks_each_season(self) -> None:
        seasons = (st.Season("summer", date(2027, 4, 1), date(2027, 9, 30)),
                   st.Season("winter", date(2027, 10, 1), date(2028, 3, 31)))
        summer = leg("SUM", start=date(2027, 4, 1), end=date(2027, 9, 30))
        winter = leg("WIN", start=date(2027, 10, 1), end=date(2028, 3, 31), quantity=15000)
        package = st.seasonal_package("GAS-YEAR", {"summer": [summer], "winter": [winter]}, seasons=seasons)
        assert [x.role for x in package.legs] == ["summer", "winter"]
        with pytest.raises(ForwardValidationError, match="outside winter"):
            st.seasonal_package("BAD", {"summer": [summer], "winter": [leg("W", start=date(2027, 9, 1),
                                                                             end=date(2027, 12, 31))]},
                                seasons=seasons)

    def test_linked_forwards_never_merge(self) -> None:
        a, b = leg("A"), leg("B", "sell", buyer=MILL, seller=MERCHANT)
        linked = st.linked_forwards("LINK", [a, b], [st.ForwardLink(link_id="L1", from_leg="A", to_leg="B",
                                                                   relation="hedge", reference="hedge memo 7")])
        assert len(linked.legs) == 2 and st.links_of(linked, "B")[0].relation == "hedge"
        with pytest.raises(ForwardValidationError, match="unknown leg"):
            st.linked_forwards("LINK", [a, b], [st.ForwardLink(link_id="L1", from_leg="A", to_leg="Z",
                                                               relation="hedge", reference="x")])


# --------------------------------------------------------------------------- 13.2 composition rules


def fixing():
    return c.PriceFixing(name="BRENT", reference=ObservableReference(observable_id="BRENT"),
                         key=ObservationKey(observation_date=TRADE + DAY))


def observation(price):
    fix = fixing()
    return Observation(observation_id="BRENT", observable_reference=fix.reference, observation_key=fix.key,
                       value=ObservationValue(value_type="decimal", value=Decimal(price), unit="USD/bbl",
                                              currency="USD"), published_at=NOW - DAY, status="final")


def cash_leg(leg_id, direction, strike, **kw):
    """The merchant holds every leg: buyer on a purchase, seller on a sale."""
    definition = instrument(leg_id, price=strike, method="cash", **kw)
    buyer, seller = (MERCHANT, BANK) if direction == "buy" else (BANK, MERCHANT)
    return st.StructureLeg(leg_id=leg_id, contract=c.cash_settled(definition, reference=fixing(),
                                                                  direction=direction),
                           buyer=buyer, seller=seller)


class TestComposition:
    def test_leg_level_and_agreed_package_settlement(self) -> None:
        rule = NettingAgreementRule(agreement_id="MA-1", netting_type=NettingType.MULTI_TRANSACTION,
                                    enforceable=True, party_a=MERCHANT, party_b=BANK)
        structure = st.multi_leg("PKG", [cash_leg("L1", "buy", 70), cash_leg("L2", "sell", 75)],
                                 package_settlement=st.PackageSettlementTerms(agreement_id="MA-1",
                                                                              netting_agreement=rule))
        pay = NOW.date() + 7 * DAY
        settlements = structure.settle_legs(ForwardContext(as_of=NOW), payment_dates={"L1": pay, "L2": pay},
                                            inputs={"L1": {"observations": [observation(78)]},
                                                    "L2": {"observations": [observation(78)]}})
        assert [s.amount.amount for s in settlements] == [80000, -30000]
        net = structure.settle_package(settlements, perspective_party=MERCHANT)
        assert net.instructions[0].net_amount == 50000

    def test_partial_leg_termination_and_version_history(self) -> None:
        structure = st.multi_leg("PKG", [leg("L1"), leg("L2", "sell", start=date(2027, 4, 1), end=date(2027, 4, 30))])
        reduced = c.deliverable(instrument("L2", quantity=6000, version=2, start=date(2027, 4, 1),
                                           end=date(2027, 4, 30)), direction="sell")
        partial = structure.terminate_leg("L2", remaining=reduced, reason="customer cut volume")
        assert partial.revision == 2 and partial.leg("L2").quantity.magnitude == 6000
        assert partial.leg("L1") is structure.leg("L1")
        ended = partial.terminate_leg("L1", reason="mutual unwind")
        assert [x.leg_id for x in ended.active_legs] == ["L2"]
        assert [r.revision for r in ended.history()] == [1, 2, 3]
        assert ended.leg_versions() == {"L1": ("1",), "L2": ("1", "2")}
        assert ended.history()[0].leg("L2").quantity.magnitude == 10000
        with pytest.raises(ForwardValidationError, match="reduces"):
            structure.terminate_leg("L2", remaining=c.deliverable(instrument("L2", version=2, start=date(2027, 4, 1),
                                                                             end=date(2027, 4, 30)),
                                                                  direction="sell"), reason="x")
        with pytest.raises(ForwardValidationError, match="already terminated"):
            ended.terminate_leg("L1", reason="again")

    def test_each_leg_keeps_its_own_terms(self) -> None:
        a = leg("A", location="ARA", payment_dates=(date(2027, 4, 5),))
        b = leg("B", "sell", buyer=MILL, seller=MERCHANT, location="USGC", end=date(2027, 3, 20))
        structure = st.multi_leg("PKG", [a, b])
        assert structure.leg("A").location != structure.leg("B").location
        assert structure.leg("A").instrument.maturity_date != structure.leg("B").instrument.maturity_date
        with pytest.raises(ForwardValidationError, match="at least two legs"):
            st.multi_leg("ONE", [a])
        with pytest.raises(ForwardValidationError, match="common unit"):
            structure.net_quantity()
        assert QuantityAmount(1, "bbl").unit == "bbl"
