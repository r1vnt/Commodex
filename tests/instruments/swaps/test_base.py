"""Swap foundation: legs, periods, instrument, product, trade, package, classification and requirements."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments import swaps as sw
from commodex.instruments.base.contract import MasterAgreementReference
from commodex.instruments.base.parties import PartyRole
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.base.types import InstrumentReference, PartyReference
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference
from commodex.instruments.swaps.base import (
    SwapInstrument,
    SwapLeg,
    SwapLegTemplate,
    SwapPackage,
    SwapProduct,
    SwapTrade,
)
from commodex.instruments.swaps.conventions import SwapConventions
from commodex.instruments.swaps.enums import (
    ClearingStatus,
    CurrencyTreatment,
    FeatureKind,
    LegStructure,
    PaymentClass,
    PeriodFixingState,
    PeriodPaymentState,
    PriceDetermination,
    QuantityKind,
    ReferenceType,
)
from commodex.instruments.swaps.exceptions import (
    InvalidSwapContractError,
    InvalidSwapLegError,
    InvalidSwapPackageError,
    InvalidSwapPriceRuleError,
    InvalidSwapQuantityError,
    InvalidSwapTermsError,
    InvalidSwapTradeError,
    SwapValidationError,
)
from commodex.instruments.swaps.requirements import RequirementKind
from commodex.instruments.swaps.terms import (
    CollateralTerms,
    SwapFeature,
    SwapFee,
    SwapFxTerms,
    SwapSettlementTerms,
)
from commodex.instruments.swaps.types import (
    AveragingMethod,
    LegPriceRule,
    LegQuantityRule,
    LegSchedule,
    ScheduledVolume,
)

SPEC = SpecificationReference(specification_id="SYNTHETIC.BRENT.SWAP")
BRENT = CommodityReference(commodity_id="BRENT")
DATED = BenchmarkReference(benchmark_id="SYN.DATED.BRENT", currency="USD", unit="bbl")
WTI = BenchmarkReference(benchmark_id="SYN.WTI", currency="USD", unit="bbl")
SOFR = BenchmarkReference(benchmark_id="SYN.SOFR", currency="USD")
INDEX = BenchmarkReference(benchmark_id="SYN.COMMODITY.INDEX", currency="USD")
AGREEMENT = MasterAgreementReference(agreement_id="SYN.MASTER.1")
JAN, END = date(2027, 1, 1), date(2027, 12, 31)


def sched(frequency):
    return LegSchedule(frequency=frequency, payment_lag=PaymentLag(offset=5))


def constant(quantity="10000", unit="bbl"):
    return LegQuantityRule(kind="constant", unit=unit, quantity=quantity)


def fixed_leg(*, leg_id="FIXED", payer="fixed_payer", receiver="floating_payer", price="70.00",
              frequency="monthly", quantity=None, currency="USD", price_currency="USD"):
    return SwapLeg(leg_id=leg_id, payer=payer, receiver=receiver, commodity=BRENT,
                   price_rule=LegPriceRule(kind="fixed", price_currency=price_currency, price_unit="USD/bbl",
                                           fixed_price=price),
                   quantity_rule=quantity or constant(), schedule=sched(frequency),
                   payment_currency=currency)


def floating_leg(*, leg_id="FLOAT", payer="floating_payer", receiver="fixed_payer", benchmarks=(DATED,),
                 weights=(), frequency="monthly", quantity=None, averaging="arithmetic_mean", currency="USD", **rule):
    return SwapLeg(leg_id=leg_id, payer=payer, receiver=receiver, commodity=BRENT,
                   price_rule=LegPriceRule(kind="floating", price_currency="USD", price_unit="USD/bbl",
                                           benchmarks=benchmarks, weights=weights, averaging=averaging, **rule),
                   quantity_rule=quantity or constant(), schedule=sched(frequency),
                   payment_currency=currency)


def swap(*legs, **kw):
    kw.setdefault("trade_date", date(2026, 12, 15))
    kw.setdefault("effective_date", JAN)
    kw.setdefault("termination_date", END)
    return SwapInstrument(instrument_id=kw.pop("instrument_id", "SWP-1"), specification=SPEC,
                          legs=legs or (fixed_leg(), floating_leg()), **kw)


class TestLegsAndPeriods:
    def test_each_leg_has_its_own_schedule(self) -> None:
        s = swap(fixed_leg(frequency="quarterly", quantity=constant("30000")), floating_leg())
        fixed, floating = s.periods("FIXED"), s.periods("FLOAT")
        assert (len(fixed), len(floating)) == (4, 12)
        assert (fixed[0].accrual_start, fixed[0].accrual_end) == (JAN, date(2027, 3, 31))
        assert (floating[1].accrual_start, floating[1].accrual_end) == (date(2027, 2, 1), date(2027, 2, 28))
        assert floating[0].period_id == "FLOAT:000" and fixed[3].period_id == "FIXED:003"
        assert floating[0].payment_date == date(2027, 2, 5)  # 5 business days after 31 January

    def test_period_state_lives_on_the_period(self) -> None:
        s = swap()
        fixed, floating = s.periods("FIXED")[0], s.periods("FLOAT")[0]
        assert fixed.fixing_state is PeriodFixingState.NOT_REQUIRED and not fixed.observed
        assert floating.fixing_state is PeriodFixingState.NOT_STARTED
        assert (floating.fixing_start, floating.fixing_end) == (JAN, date(2027, 1, 31))
        assert fixed.determination_date == JAN and floating.determination_date == date(2027, 1, 31)
        feb = s.periods("FLOAT")[1].with_state(fixing=PeriodFixingState.IN_PROGRESS)
        jan_due = floating.with_state(fixing=PeriodFixingState.FIXED, payment=PeriodPaymentState.DUE)
        assert feb.fixing_state is PeriodFixingState.IN_PROGRESS and jan_due.payment_state is PeriodPaymentState.DUE

    def test_quantity_comes_from_the_period(self) -> None:
        q1 = [ScheduledVolume(period_start=date(2027, m, 1), quantity=v)
              for m, v in ((1, "10000"), (2, "12000"), (3, "15000"))]
        s = swap(fixed_leg(quantity=LegQuantityRule(kind="scheduled", unit="bbl", schedule=q1)),
                 floating_leg(quantity=LegQuantityRule(kind="scheduled", unit="bbl", schedule=q1)),
                 termination_date=date(2027, 3, 31))
        assert [p.quantity for p in s.periods("FIXED")] == [D(10000), D(12000), D(15000)]
        with pytest.raises(InvalidSwapQuantityError, match="missing 2027-03-01"):
            swap(fixed_leg(quantity=LegQuantityRule(kind="scheduled", unit="bbl", schedule=q1[:2])),
                 floating_leg(), termination_date=date(2027, 3, 31))

    def test_rate_based_quantity_counts_the_period_days(self) -> None:
        daily = LegQuantityRule(kind="rate_based", unit="bbl", rate="1000", rate_basis="calendar_days")
        s = swap(fixed_leg(quantity=daily), floating_leg(quantity=daily))
        assert [p.quantity for p in s.periods("FIXED")[:2]] == [D(31000), D(28000)]
        business = LegQuantityRule(kind="rate_based", unit="bbl", rate="1000", rate_basis="business_days")
        assert swap(fixed_leg(quantity=business), floating_leg()).periods("FIXED")[0].quantity == D(21000)

    def test_production_linked_quantity_is_unknown_until_reported(self) -> None:
        production = LegQuantityRule(kind="production_linked", unit="bbl", production_key="SYN.FIELD.A", share="0.5")
        s = swap(fixed_leg(quantity=production), floating_leg(quantity=production))
        period = s.periods("FIXED")[0]
        assert period.quantity is None and period.determination_date == date(2027, 1, 31)
        volumes = s.get_requirements().of_kind(RequirementKind.VOLUME)
        assert len(volumes) == 24 and volumes[0].key == "SYN.FIELD.A"

    def test_lagged_average_fixes_before_the_period(self) -> None:
        lagged = floating_leg(lag_months=3, window_months=6)
        period = swap(fixed_leg(), lagged).periods("FLOAT")[3]  # April 2027
        # six months ending three months before April: July to December 2026
        assert (period.fixing_start, period.fixing_end) == (date(2026, 7, 1), date(2026, 12, 31))
        assert lagged.price_rule.determination is PriceDetermination.LAGGED_AVERAGE

    def test_leg_rules_are_validated(self) -> None:
        with pytest.raises(InvalidSwapPriceRuleError, match="no benchmark"):
            LegPriceRule(kind="fixed", price_currency="USD", fixed_price="70", benchmarks=(DATED,))
        with pytest.raises(InvalidSwapPriceRuleError, match="spread"):
            LegPriceRule(kind="floating", price_currency="USD", benchmarks=(DATED, WTI), reference_type="spread")
        with pytest.raises(InvalidSwapPriceRuleError, match="exact"):
            LegPriceRule(kind="fixed", price_currency="USD", fixed_price=70.0)
        with pytest.raises(InvalidSwapQuantityError, match="does not use"):
            LegQuantityRule(kind="constant", unit="bbl", quantity="1", rate="2")
        with pytest.raises(InvalidSwapLegError, match="not to itself"):
            fixed_leg(payer="fixed_payer", receiver="fixed_payer")
        with pytest.raises(InvalidSwapLegError, match="name it"):
            SwapLeg(leg_id="X", payer="payer", receiver="receiver", commodity=None,
                    price_rule=LegPriceRule(kind="fixed", price_currency="USD", fixed_price="1"),
                    quantity_rule=constant(), schedule=sched("monthly"), payment_currency="USD")


class TestInstrument:
    def test_roles_not_a_buy_or_sell_flag(self) -> None:
        s = swap()
        assert s.roles == {PartyRole.FIXED_PAYER, PartyRole.FLOATING_PAYER}
        with pytest.raises(InvalidSwapContractError, match="nothing is exchanged"):
            swap(fixed_leg(), floating_leg(payer="fixed_payer", receiver="floating_payer"))
        with pytest.raises(InvalidSwapContractError, match="two parties"):
            swap(fixed_leg(), floating_leg(payer="floating_payer", receiver="agent"))
        with pytest.raises(InvalidSwapContractError, match="at least two"):
            swap(fixed_leg())

    def test_currency_conversion_must_be_stated(self) -> None:
        eur_leg = fixed_leg(currency="EUR")
        with pytest.raises(InvalidSwapTermsError, match="how it is converted"):
            swap(eur_leg, floating_leg())
        # A quanto: both legs price in USD and pay in EUR at a fixed contractual rate.
        quanto = swap(eur_leg, floating_leg(currency="EUR"), settlement_terms=SwapSettlementTerms(
            fx=SwapFxTerms(kind="quanto_fixed", base="EUR", quote="USD", fixed_rate="1.10")))
        assert quanto.classification.currency is CurrencyTreatment.QUANTO
        converted = swap(eur_leg, floating_leg(currency="EUR"), settlement_terms=SwapSettlementTerms(
            fx=SwapFxTerms(kind="floating_fixing", base="EUR", quote="USD", fixing_source="SYN.FX")))
        assert converted.classification.currency is CurrencyTreatment.CONVERTED
        fx = converted.get_requirements().of_kind(RequirementKind.FX)
        assert len(fx) == 24 and fx[0].window_start == date(2027, 2, 3)  # two business days before payment

    def test_cross_currency_legs(self) -> None:
        euro_fixed = SwapLeg(leg_id="FIXED", payer="fixed_payer", receiver="floating_payer", commodity=BRENT,
                             price_rule=LegPriceRule(kind="fixed", price_currency="EUR", fixed_price="64"),
                             quantity_rule=constant(), schedule=sched("monthly"),
                             payment_currency="EUR")
        assert swap(euro_fixed, floating_leg()).classification.currency is CurrencyTreatment.CROSS_CURRENCY

    def test_fees_features_and_collateral_stay_between_the_parties(self) -> None:
        fee = SwapFee(fee_id="F1", kind="brokerage", payer="fixed_payer", receiver="agent", amount="100",
                      currency="USD", payment_date=JAN)
        with pytest.raises(InvalidSwapTermsError, match="two parties"):
            swap(fees=(fee,))
        cap = SwapFeature(feature_id="CAP", kind="bounded", leg_ids=("FLOAT",), terms={"cap": D(90)})
        cancel = SwapFeature(feature_id="C1", kind="cancellable", holder="fixed_payer",
                             terms={"exercise_dates": [date(2027, 6, 30)]})
        s = swap(features=(cap, cancel))
        assert s.classification.features == (FeatureKind.BOUNDED, FeatureKind.CANCELLABLE)
        (election,) = s.get_requirements().of_kind(RequirementKind.ELECTION)
        assert election.key == "C1" and election.needed_by == date(2027, 6, 30)
        with pytest.raises(InvalidSwapTermsError, match="cleared"):
            swap(collateral_terms=CollateralTerms(currency="USD", cleared=True))
        with pytest.raises(sw.exceptions.InvalidSwapFeatureError, match="names the party"):
            SwapFeature(feature_id="X", kind="extendible", terms={"extension_date": END})

    def test_builds_the_shared_base_instrument(self) -> None:
        s = swap(conventions=SwapConventions(agreement=AGREEMENT, netting_set="NS1"))
        base = s.base_instrument
        assert base.instrument_type.value == "swap" and len(base.terms.legs) == 2
        assert base.terms.parameters["leg_structure"] == "fixed_floating"
        assert base.terms.parameters["agreement_id"] == "SYN.MASTER.1"


class TestClassification:
    def test_dimensions(self) -> None:
        c = swap().classification
        assert (c.leg_structure, c.reference, c.price_determination, c.quantity) == (
            LegStructure.FIXED_FLOATING, ReferenceType.SINGLE_BENCHMARK, PriceDetermination.AVERAGE,
            QuantityKind.CONSTANT)
        assert (c.payment, c.currency, c.clearing, c.features) == (
            PaymentClass.NET, CurrencyTreatment.SINGLE, ClearingStatus.BILATERAL, ())

    def test_basis_is_floating_floating_with_a_spread_reference(self) -> None:
        spread = floating_leg(leg_id="SPREAD", payer="fixed_payer", receiver="floating_payer",
                              benchmarks=(DATED, WTI), weights=("1", "-1"))
        c = swap(floating_leg(), spread, conventions=SwapConventions(common_pricing="common_pricing")).classification
        assert c.leg_structure is LegStructure.FLOATING_FLOATING and c.reference is ReferenceType.SPREAD
        with pytest.raises(InvalidSwapTermsError, match="common pricing"):  # two averaged benchmarks, no term
            swap(floating_leg(), spread)

    def test_return_financing(self) -> None:
        total_return = SwapLeg(leg_id="TR", payer="payer", receiver="receiver", commodity=BRENT,
                               price_rule=LegPriceRule(kind="total_return", price_currency="USD", benchmarks=(INDEX,),
                                                       initial_level="100"),
                               quantity_rule=constant("1000", "units"), schedule=sched("quarterly"),
                               payment_currency="USD")
        financing = SwapLeg(leg_id="FIN", payer="receiver", receiver="payer", commodity=None,
                            price_rule=LegPriceRule(kind="financing", price_currency="USD", benchmarks=(SOFR,),
                                                    differential="0.0025", day_count_convention="ACT/360"),
                            quantity_rule=LegQuantityRule(kind="notional", unit="USD", quantity="10000000"), schedule=sched("quarterly"),
                            payment_currency="USD")
        s = swap(total_return, financing)
        assert s.classification.leg_structure is LegStructure.RETURN_FINANCING
        assert s.classification.reference is ReferenceType.INDEX
        assert s.periods("FIN")[0].year_fraction == D(90) / D(360)  # 90 days, 1 January to 1 April
        assert len(s.get_requirements().of_kind(RequirementKind.RATE)) == 4

    def test_weighted_average_and_cleared(self) -> None:
        weighted = floating_leg(averaging=AveragingMethod.VOLUME_WEIGHTED_MEAN)
        c = swap(fixed_leg(), weighted, conventions=SwapConventions(
            clearing_house=PartyReference(party_id="SYN.CCP")),
            collateral_terms=CollateralTerms(currency="USD", cleared=True)).classification
        assert c.price_determination is PriceDetermination.WEIGHTED_AVERAGE and c.clearing is ClearingStatus.CLEARED


class TestProductTradeAndPackage:
    def test_product_templates_fix_leg_kinds_and_frequencies(self) -> None:
        product = SwapProduct(product_id="SYN.BRENT.MONTHLY", specification=SPEC, leg_templates=(
            SwapLegTemplate(leg_id="FIXED", kind="fixed", frequency="monthly"),
            SwapLegTemplate(leg_id="FLOAT", kind="floating", frequency="monthly",
                            benchmark_ids=("SYN.DATED.BRENT",))))
        made = product.create_instrument(instrument_id="SWP-2", trade_date=date(2026, 12, 15), effective_date=JAN,
                                         termination_date=END, legs=(fixed_leg(), floating_leg()))
        assert made.product_id == "SYN.BRENT.MONTHLY"
        with pytest.raises(InvalidSwapContractError, match="frequency quarterly, not monthly"):
            product.create_instrument(instrument_id="SWP-3", trade_date=date(2026, 12, 15), effective_date=JAN,
                                      termination_date=END, legs=(fixed_leg(frequency="quarterly"), floating_leg()))

    def test_trade_maps_roles_to_real_parties(self) -> None:
        s = swap(conventions=SwapConventions(agreement=AGREEMENT))
        producer, bank = PartyReference(party_id="SYN.PRODUCER"), PartyReference(party_id="SYN.BANK")
        trade = SwapTrade(trade_id="T1", instrument=s, executed_at=datetime(2026, 12, 15, 15, tzinfo=UTC),
                          parties={"floating_payer": producer, "fixed_payer": bank})
        assert trade.payer_of("FLOAT") == producer and trade.receiver_of("FLOAT") == bank
        assert trade.agreement == AGREEMENT and trade.trade_date == date(2026, 12, 15)
        with pytest.raises(InvalidSwapTradeError, match="different parties"):
            SwapTrade(trade_id="T2", instrument=s, executed_at=trade.executed_at,
                      parties={"floating_payer": bank, "fixed_payer": bank})
        with pytest.raises(InvalidSwapTradeError, match="different agreement"):
            SwapTrade(trade_id="T3", instrument=s, executed_at=trade.executed_at, parties=trade.parties,
                      agreement=MasterAgreementReference(agreement_id="OTHER"))
        package = SwapPackage(package_id="P1", agreed_at=trade.executed_at, trades=(
            trade, SwapTrade(trade_id="T4", instrument=swap(instrument_id="SWP-9"), executed_at=trade.executed_at,
                             parties=trade.parties)))
        assert package.trade("T4").instrument.instrument_id == "SWP-9"
        with pytest.raises(InvalidSwapPackageError, match="twice"):
            SwapPackage(package_id="P2", agreed_at=trade.executed_at,
                        trades=(trade, SwapTrade(trade_id="T5", instrument=s, executed_at=trade.executed_at,
                                                 parties=trade.parties)))

    def test_linked_physical_needs_its_physical_reference(self) -> None:
        with pytest.raises(InvalidSwapTermsError, match="names its physical exchange"):
            SwapSettlementTerms(settlement_style="linked_physical")
        terms = SwapSettlementTerms(settlement_style="linked_physical",
                                    linked_physical=(InstrumentReference(instrument_id="PHYS-1"),))
        assert swap(settlement_terms=terms).classification.settlement.value == "linked_physical"

    def test_errors_derive_from_the_instrument_hierarchy(self) -> None:
        assert issubclass(InvalidSwapContractError, SwapValidationError)
        assert issubclass(SwapValidationError, ValueError)


def test_swaps_never_import_spot_forwards_or_futures() -> None:
    root = Path(sw.__file__).parent
    pattern = re.compile(r"^\s*(from|import)\s+[.\w]*\b(spot|forwards|futures)\b", re.MULTILINE)
    offenders = [str(p.relative_to(root)) for p in root.rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
