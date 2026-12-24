"""Futures listing: contract identity and symbols, maturities, specification versions, chains and fungibility."""

from __future__ import annotations

import dataclasses
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.calendar.cycles.base import get_contract_cycle
from commodex.core.calendar.cycles.historical import ListingEvent, ListingLedger
from commodex.core.calendar.enums import VerificationStatus
from commodex.core.calendar.lifecycle.enums import (
    ContractEventType,
    EventApplicability,
    EventResolutionStatus,
    LifecycleCompleteness,
    SettlementMethod,
)
from commodex.core.calendar.lifecycle.types import (
    ContractEvent,
    ContractLifecycle,
    ContractReference,
)
from commodex.core.calendar.prompts.year_codes import YearResolutionContext
from commodex.core.calendar.types import CalendarProvenance, UTCTimestamp, YearMonth
from commodex.instruments import futures as fu
from commodex.instruments.base.references import LocationReference, MarketReference
from commodex.instruments.base.types import PartyReference
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import listing as fl
from commodex.instruments.lifecycle.listings.contract_series import ListedContractSeries
from commodex.instruments.lifecycle.listings.types import ListingRecord
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference

CBOT = MarketReference(market_id="SYNTHETIC.CBOT", market_type="exchange")
SPEC_V1 = SpecificationReference(specification_id="SYNTHETIC.CORN", version="1")
SPEC_V2 = SpecificationReference(specification_id="SYNTHETIC.CORN", version="2")


def lifecycle(product, maturity, *, ltd=None, fnd=None):
    """A synthetic lifecycle: last trading day mid-month unless given, first notice day before the month."""
    ltd = ltd or maturity.start + timedelta(days=13)
    contract = f"{product}-{maturity.name}"
    events = {"LTD": ltd, "FSD": ltd, **({"FND": fnd} if fnd else {})}

    def event(kind, day):
        return ContractEvent(contract_id=contract, event_type=ContractEventType(kind), occurrence_index=0, value=day,
                             applicability=EventApplicability.REQUIRED, status=EventResolutionStatus.CONFIRMED,
                             rule_id=f"rule.{kind}", rule_version="1")

    return ContractLifecycle(
        contract=ContractReference(contract_id=contract, product_id=product,
                                   tenor=maturity.contract_month or YearMonth(maturity.start.year, maturity.start.month)),
        definition_version="1", events=tuple(event(k, d) for k, d in events.items()), windows=(),
        settlement_method=SettlementMethod.PHYSICAL, as_of=None, recorded_as_of=None, registry_hash="synthetic",
        completeness=LifecycleCompleteness.COMPLETE)


def corn(product_id="CBOT.ZC", market=CBOT, clearing="SYNTHETIC.CCP"):
    return fc.physical_product(
        product_id=product_id, specification=SPEC_V1, commodity=CommodityReference(commodity_id="CORN"),
        market_reference=market, assignment_method="oldest_long",
        economics=fu.ContractEconomics(contract_size=5000, size_unit="bu", currency="USD", quotation_unit="USc/bu",
                                       price_scale=D("0.01"), tick_size=D("0.25")),
        delivery_terms=fu.FuturesDeliveryTerms(delivery_style="single_window",
                                               locations=(LocationReference(location_id="SYNTHETIC.ILLINOIS"),)),
        conventions=fu.FuturesConventions(clearing_house_id=clearing))


def corn_lifecycle(maturity):
    return lifecycle("CBOT.ZC", maturity, fnd=maturity.start - timedelta(days=1))


class TestIdentityAndSymbols:
    def test_symbol_is_an_alias_of_the_identity(self) -> None:
        z27 = corn().create_instrument(maturity=fu.FuturesMaturity.monthly(2027, 12),
                                       lifecycle=corn_lifecycle(fu.FuturesMaturity.monthly(2027, 12)))
        identity = fu.ContractIdentity.of(z27)
        assert identity.key == "SYNTHETIC.CBOT:CBOT.ZC:2027-12@1"
        renamed = fl.SymbolBook((fl.SymbolAlias(symbol="ZCZ7", identity=identity, valid_from=date(2025, 1, 1)),)) \
            .rename(identity, "XCZ7", date(2027, 6, 1))
        assert renamed.resolve("ZCZ7", date(2027, 5, 31)) == renamed.resolve("XCZ7", date(2027, 6, 1)) == identity
        assert renamed.symbols_for(identity) == ("XCZ7", "ZCZ7")
        with pytest.raises(fu.FuturesValidationError, match="names no contract"):
            renamed.resolve("ZCZ7", date(2027, 6, 1))
        # Ten years on the exchange reuses ZCZ7 for another contract: a later period, a different identity.
        z37 = fu.ContractIdentity(venue_id="SYNTHETIC.CBOT", product_id="CBOT.ZC", maturity="2037-12",
                                  specification_version="4")
        reused = renamed.with_alias(fl.SymbolAlias(symbol="ZCZ7", identity=z37, valid_from=date(2035, 1, 1)))
        assert reused.resolve("ZCZ7", date(2036, 1, 1)) == z37
        with pytest.raises(fu.FuturesValidationError, match="two contracts at once"):
            reused.with_alias(fl.SymbolAlias(symbol="ZCZ7", identity=z37, valid_from=date(2026, 1, 1),
                                             valid_to=date(2027, 1, 1)))

    def test_one_digit_years_need_a_reference_date(self) -> None:
        roots = ("C", "CL", "ZC")
        parsed = fl.parse_symbol("CLZ7", roots=roots, context=YearResolutionContext(reference_date=date(2026, 12, 1)))
        assert (parsed.root, parsed.contract_month) == ("CL", YearMonth(2027, 12))
        earlier = fl.parse_symbol("CLZ7", roots=roots, context=YearResolutionContext(reference_date=date(2016, 6, 1)))
        assert earlier.contract_month == YearMonth(2017, 12)
        with pytest.raises(fu.FuturesValidationError, match="YearResolutionContext"):
            fl.parse_symbol("CLZ7", roots=roots)
        assert fl.parse_symbol("CLZ2027", roots=roots).contract_month == YearMonth(2027, 12)
        with pytest.raises(fu.FuturesValidationError, match="known root"):
            fl.parse_symbol("NGZ7", roots=roots, context=YearResolutionContext(reference_date=date(2026, 1, 1)))
        assert fl.format_symbol("cl", YearMonth(2027, 12)) == "CLZ7"
        assert fl.format_symbol("CL", YearMonth(2027, 12), digits=2) == "CLZ27"


class TestMaturities:
    def test_expiry_month_is_not_the_delivery_month(self) -> None:
        crude = fc.cash_settled_product(
            product_id="CL", specification=SPEC_V1, commodity=CommodityReference(commodity_id="WTI"),
            market_reference=CBOT, economics=fu.ContractEconomics(
                contract_size=1000, size_unit="bbl", currency="USD", quotation_unit="USD/bbl", tick_size=D("0.01")))
        jan = fu.FuturesMaturity.monthly(2028, 1)
        contract = crude.create_instrument(maturity=jan, lifecycle=lifecycle("CL", jan, ltd=date(2027, 12, 20)))
        timing = fl.maturity_timing(contract)
        assert timing.delivery_month == YearMonth(2028, 1) and timing.expiry_month == YearMonth(2027, 12)
        assert timing.months_before_delivery == 1 and timing.expires_before_delivery_month
        assert not fl.in_delivery_risk(contract, date(2028, 1, 5))  # cash settled
        march = fu.FuturesMaturity.monthly(2027, 3)
        zc = corn().create_instrument(maturity=march, lifecycle=corn_lifecycle(march))
        assert fl.maturity_timing(zc).months_before_delivery == 0
        assert fl.in_delivery_risk(zc, date(2027, 2, 28)) and not fl.in_delivery_risk(zc, date(2027, 2, 27))

    def test_tenors_become_maturities(self) -> None:
        assert fl.maturity_for_tenor(YearMonth(2027, 5)) == fu.FuturesMaturity.monthly(2027, 5)
        assert fl.maturity_for_tenor(date(2027, 3, 17), "daily_prompt").maturity_type is fu.MaturityType.DAILY_PROMPT


class TestSpecificationVersions:
    def test_changes_apply_only_to_named_maturities(self) -> None:
        announced = datetime(2027, 4, 1, tzinfo=UTC)
        schedule = fl.SpecificationSchedule(base=SPEC_V1, changes=(fl.SpecificationChange(
            specification=SPEC_V2, from_maturity=fu.FuturesMaturity.monthly(2028, 3), announced_at=announced),))
        series = fl.ProductSeries(product=corn(), specifications=schedule)
        dec27, mar28 = fu.FuturesMaturity.monthly(2027, 12), fu.FuturesMaturity.monthly(2028, 3)
        assert series.instrument(dec27, corn_lifecycle).specification == SPEC_V1  # already trading: keeps v1
        assert series.instrument(mar28, corn_lifecycle).specification == SPEC_V2
        before = series.instrument(mar28, corn_lifecycle, as_of=datetime(2027, 3, 1, tzinfo=UTC))
        assert before.specification == SPEC_V1  # not yet announced
        assert fu.ContractIdentity.of(series.instrument(mar28, corn_lifecycle)).specification_version == "2"
        named = fl.SpecificationSchedule(base=SPEC_V1, changes=(fl.SpecificationChange(
            specification=SPEC_V2, maturities=("2027-12",)),))
        assert named.for_maturity(dec27) == SPEC_V2 and named.for_maturity(mar28) == SPEC_V1


def _prov(when):
    return CalendarProvenance(source="exchange_notice", source_url="https://example.invalid/notice",
                              published_at=UTCTimestamp(when), verification_status=VerificationStatus.SYNTHETIC)


class TestChains:
    def test_chain_from_the_core_cycle(self) -> None:
        series = fl.ProductSeries(product=corn())
        chain = fl.chain_from_source(series, get_contract_cycle("CBOT.CORN.ZC"), reference_date=date(2026, 12, 1),
                                     as_of=datetime(2026, 12, 1, tzinfo=UTC), lifecycle_for=corn_lifecycle)
        names = [i.maturity.name for i in chain.instruments]
        assert names[:3] == ["2026-12", "2027-03", "2027-05"] and len(names) == 12
        assert all(isinstance(i, fu.FuturesInstrument) for i in chain.instruments)
        assert chain.front().maturity.name == "2026-12"
        assert chain.front(on=date(2026, 12, 20)).maturity.name == "2027-03"  # December stopped trading on the 14th
        assert chain.nth(2).maturity.name == "2027-03"
        assert chain.front(exclude_delivery_risk=True).maturity.name == "2027-03"  # December is in notice
        assert chain.nearest(date(2027, 8, 1)).maturity.name == "2027-07"  # tie with September: the earlier
        assert chain.most_liquid({"CBOT.ZC-2027-03": 900, "CBOT.ZC-2027-05": 1200}).maturity.name == "2027-05"
        assert YearMonth(2027, 1) in chain.missing_months() and YearMonth(2027, 3) not in chain.missing_months()
        assert chain.filter(statuses=["expired"], on=date(2026, 12, 20)).instruments[0].maturity.name == "2026-12"
        assert chain.filter(maturity_types=["daily"]).instruments == ()

    def test_chain_as_of_a_past_date_has_no_later_listings(self) -> None:
        t_jan, t_dec10 = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 12, 10, 12, tzinfo=UTC)
        base = get_contract_cycle("CBOT.CORN.ZC")
        ledger = ListingLedger("CBOT.ZC").append_event(ListingEvent(
            event_id="EV-1", product_id="CBOT.ZC", event_type="initial_contract_listing",
            affected_tenors=(YearMonth(2027, 3), YearMonth(2027, 5)), published_at=t_jan, recorded_at=t_jan,
            effective_at=t_jan, supersedes=(), provenance=_prov(t_jan), cycle=base)).append_event(ListingEvent(
                event_id="EV-2", product_id="CBOT.ZC", event_type="additional_maturity_listing",
                affected_tenors=(YearMonth(2027, 2),), published_at=t_dec10, recorded_at=t_dec10,
                effective_at=t_dec10, supersedes=(), provenance=_prov(t_dec10)))
        series = fl.ProductSeries(product=corn())
        early = fl.chain_from_source(series, ledger, reference_date=date(2026, 12, 1),
                                     as_of=datetime(2026, 12, 5, tzinfo=UTC), lifecycle_for=corn_lifecycle)
        late = fl.chain_from_source(series, ledger, reference_date=date(2026, 12, 1),
                                    as_of=datetime(2026, 12, 12, tzinfo=UTC), lifecycle_for=corn_lifecycle)
        assert "2027-02" not in [i.maturity.name for i in early.instruments]
        assert "2027-02" in [i.maturity.name for i in late.instruments]
        assert late.front().maturity.name == "2027-02"

    def test_projected_contracts_are_kept_apart(self) -> None:
        def record(month, status, confirmed):
            return ListingRecord(listing_id=f"L-{month}", instrument_id=f"ZC-2027-{month:02d}", product_id="CBOT.ZC",
                                 status=status, is_confirmed=confirmed, contract_month=YearMonth(2027, month))

        listings = ListedContractSeries(product_id="CBOT.ZC", records=(
            record(3, "active", True), record(5, "listed_confirmed", True), record(7, "projected", False)))
        series = fl.ProductSeries(product=corn(), listings=listings)
        chain = fl.chain_from_listings(series, reference_date=date(2027, 1, 4), lifecycle_for=corn_lifecycle)
        assert [i.instrument_id for i in chain.confirmed.instruments] == ["ZC-2027-03", "ZC-2027-05"]
        assert [i.instrument_id for i in chain.projected.instruments] == ["ZC-2027-07"]
        assert [e.status for e in chain.entries] == [fu.ListingStatus.TRADING, fu.ListingStatus.LISTED,
                                                     fu.ListingStatus.PROJECTED]
        assert chain.nth(2).instrument_id == "ZC-2027-05"
        with pytest.raises(fu.FuturesValidationError, match="2 live contracts"):
            chain.nth(3)
        assert chain.nth(3, include_projected=True).instrument_id == "ZC-2027-07"
        without = fl.chain_from_listings(series, reference_date=date(2027, 1, 4), lifecycle_for=corn_lifecycle,
                                         include_projected=False)
        assert len(without.entries) == 2


def _trade(instrument, account="A1", tid="T1", side="buy", cleared_with=None):
    return fu.FuturesTrade(trade_id=tid, instrument=instrument, account_id=account, side=side, contracts=1,
                           price=D("450.25"), executed_at=datetime(2027, 1, 5, 15, tzinfo=UTC),
                           cleared_with=cleared_with)


class TestFungibility:
    def test_offset_needs_same_contract_account_and_clearing_house(self) -> None:
        march = fu.FuturesMaturity.monthly(2027, 3)
        zc = corn().create_instrument(maturity=march, lifecycle=corn_lifecycle(march))
        assert fl.can_offset(_trade(zc), _trade(zc, tid="T2", side="sell"))
        other_account = fl.can_offset(_trade(zc), _trade(zc, account="A2", tid="T2"))
        assert not other_account and "different accounts" in other_account.reasons[0]
        moved = fl.can_offset(_trade(zc), _trade(zc, tid="T2", cleared_with=PartyReference(party_id="OTHER.CCP")))
        assert not moved and "different clearing houses" in moved.reasons[0]
        elsewhere = corn(market=MarketReference(market_id="SYNTHETIC.OTHER", market_type="exchange"))
        twin = elsewhere.create_instrument(maturity=march, lifecycle=corn_lifecycle(march))
        decision = fl.can_offset(_trade(zc), _trade(twin, tid="T2"))
        assert not decision and any("different venues" in r for r in decision.reasons)
        unknown = corn(clearing=None).create_instrument(maturity=march, lifecycle=corn_lifecycle(march))
        assert "not known" in fl.can_offset(_trade(unknown), _trade(unknown, tid="T2")).reasons[0]

    def test_declared_exceptions(self) -> None:
        march = fu.FuturesMaturity.monthly(2027, 3)
        parent = corn()
        mini = fc.size_variant_of(parent, product_id="CBOT.XC", ratio=D("0.2"), size_class="mini",
                                  specification=SPEC_V1, settle_against_parent=False)
        mini = dataclasses.replace(mini, variants=tuple(
            dataclasses.replace(v, fungible=True) if v.variant is fu.ContractVariant.SIZE_VARIANT else v
            for v in mini.variants))
        rules = fl.rules_from_size_variants([parent, mini])
        assert len(rules) == 1 and rules[0].ratio == D("0.2")
        standard = parent.create_instrument(maturity=march, lifecycle=corn_lifecycle(march))
        small = mini.create_instrument(maturity=march, lifecycle=lifecycle("CBOT.XC", march))
        assert fl.convert_contracts(small, 10, standard, rules, clearing_house_id="SYNTHETIC.CCP") == 2
        with pytest.raises(fu.InvalidFuturesQuantityError, match="not a whole number"):
            fl.convert_contracts(small, 7, standard, rules, clearing_house_id="SYNTHETIC.CCP")
        with pytest.raises(fu.FuturesValidationError, match="No declared rule"):
            fl.convert_contracts(standard, 1, small, rules)
        assert not fl.can_offset(_trade(small), _trade(standard, tid="T2"))  # conversion is not offset
        # A mutual-offset arrangement between two venues is declared, never assumed.
        other = corn(product_id="OTHER.ZC", market=MarketReference(market_id="SYNTHETIC.OTHER",
                                                                   market_type="exchange"))
        twin = other.create_instrument(maturity=march, lifecycle=lifecycle("OTHER.ZC", march))
        assert not fl.can_offset(_trade(standard), _trade(twin, tid="T2"))
        mutual = fl.FungibilityRule(from_product="CBOT.ZC", to_product="OTHER.ZC", ratio=1, offsets=True,
                                    cross_venue=True, clearing_house_id="SYNTHETIC.CCP")
        decision = fl.can_offset(_trade(standard), _trade(twin, tid="T2"), rules=[mutual])
        assert decision and decision.rule is mutual
        same_venue_only = dataclasses.replace(mutual, cross_venue=False)
        assert not fl.can_offset(_trade(standard), _trade(twin, tid="T2"), rules=[same_venue_only])
        with pytest.raises(fu.FuturesValidationError, match="different products"):
            fl.FungibilityRule(from_product="CBOT.ZC", to_product="CBOT.ZC", ratio=1, offsets=True)
