"""Section 7 (pricing): contractual price rules, averaging, basis comparability, elections and escalation."""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar import fixing_schedules as fs
from commodex.core.calendar import pricing_periods as pp
from commodex.core.calendar.benchmark_calendars.providers import AssessmentSeriesSpec
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.types import TimeInterval, UTCTimestamp, YearMonth
from commodex.instruments.base.references import BenchmarkReference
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
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
)
from commodex.instruments.payoffs.expressions import ObservableValue

TRADE = date(2027, 1, 1)
NOW = datetime(2027, 3, 1, tzinfo=UTC)
CTX = ForwardContext(as_of=NOW)
DAY = timedelta(days=1)
QUOTE = {"currency": "USD", "quotation_unit": "USD/bbl"}


def fixing(name, day, *, publication=None, **kw):
    return c.PriceFixing(name=name, reference=ObservableReference(observable_id=name),
                         key=ObservationKey(observation_date=day), publication=publication, **kw)


def observation(fix, price, *, unit="USD/bbl", currency="USD", **kw):
    fields = {"observation_id": fix.name, "observable_reference": fix.reference, "observation_key": fix.key,
              "value": ObservationValue(value_type="decimal", value=Decimal(price), unit=unit, currency=currency),
              "published_at": NOW - DAY, "status": "final"}
    fields.update(kw)
    return Observation(**fields)


A = fixing("A", TRADE + DAY)
B = fixing("B", TRADE + 2 * DAY)
RECORDS = (observation(A, 80), observation(B, 60))


def resolve(terms, **inputs):
    return p.resolve_forward_price(terms, context=CTX, observations=RECORDS, **inputs)


def instrument(price, reference_quantity=1000, *, method="cash"):
    return ForwardInstrument(
        instrument_id="F", commodity=CommodityReference(commodity_id="OIL"),
        specification=SpecificationReference(specification_id="OIL-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=reference_quantity, unit="bbl"),
        pricing_terms=price, delivery_terms=ForwardDeliveryTerms(),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency="USD"),
        maturity_date=NOW.date() + 5 * DAY,
    )


# --------------------------------------------------------------------------- 7.1 pricing methods


class TestPricingMethods:
    def test_fixed_floating_indexed_differential_multi_index(self) -> None:
        assert resolve(p.fixed_price(75, **QUOTE)).unit_price == 75
        floating = p.floating_price(BenchmarkReference(benchmark_id="A"), **QUOTE)
        assert resolve(floating, observation_key=A.key).unit_price == 80
        assert resolve(p.indexed_price(A, multiplier=Decimal("1.1"), differential=-3, **QUOTE)).unit_price == 85
        assert resolve(p.differential_price(A, 2, **QUOTE)).unit_price == 82
        assert resolve(p.multi_index_price([(A, Decimal(".5")), (B, Decimal(".5"))], differential=1,
                                           **QUOTE)).unit_price == 71

    def test_average_weights_are_normalised(self) -> None:
        assert resolve(p.average_price([A, B], weights=[2, 2], **QUOTE)).unit_price == 70
        assert resolve(p.average_price([A, B], weights=[1, 3], **QUOTE)).unit_price == 65

    def test_tiered_by_quantity_and_by_time(self) -> None:
        tiers = p.tiered_price([(0, 80), (500, 78)], quantity_unit="bbl", **QUOTE)
        assert resolve(tiers, payable_quantity=1000, quantity_unit="bbl").unit_price == 78
        assert resolve(tiers, payable_quantity=100, quantity_unit="bbl").unit_price == 80
        dated = p.time_tiered_price([(TRADE, p.fixed_price(70, **QUOTE)), (date(2027, 2, 1), p.fixed_price(72, **QUOTE))],
                                    pricing_date=date(2027, 2, 10))
        assert resolve(dated).unit_price == 72

    def test_provisional_is_not_final(self) -> None:
        terms = p.provisional_price(70, final_terms=p.indexed_price(A, **QUOTE))
        provisional = p.resolve_forward_price(terms, context=CTX, provisional=True)
        assert (provisional.unit_price, provisional.status) == (70, p.PriceStatus.PROVISIONAL)
        assert not p.resolve_forward_price(terms, context=CTX).is_resolved
        assert resolve(terms).unit_price == 80

    def test_deferred_price_waits_for_determination(self) -> None:
        contract = c.deliverable(replace(instrument(p.indexed_price(A, **QUOTE)), settlement_terms=ForwardSettlementTerms(
            settlement_method="physical", settlement_currency="USD"), delivery_terms=ForwardDeliveryTerms(
            delivery_start=NOW.date(), delivery_end=NOW.date() + 5 * DAY)), direction="buy")
        deferred = p.deferred_price(contract, determination_date=NOW.date() + DAY)
        assert "price_setting" in deferred.resolve(CTX, observations=RECORDS).outstanding

    def test_caps_floors_and_components(self) -> None:
        capped = p.bounded_price(p.indexed_price(A, **QUOTE), cap=75)
        assert resolve(capped).unit_price == 75
        assert resolve(p.bounded_price(p.indexed_price(B, **QUOTE), floor=65)).unit_price == 65
        with pytest.raises(ForwardValidationError, match="floor cannot exceed"):
            p.bounded_price(capped, floor=78)
        with pytest.raises(ForwardValidationError):
            p.bounded_price(capped, cap=90)
        with pytest.raises(ForwardValidationError):
            p.bounded_price(capped, floor=76, cap=74)
        unit = "USD/bbl"
        component = p.component_price([(1, ObservableValue("A", unit)), (Decimal(".5"), ObservableValue("B", unit))],
                                      fixings=(A, B), **QUOTE)
        assert resolve(component).unit_price == 110


# --------------------------------------------------------------------------- 7.2 averaging


def _period():
    def utc(m=12, d=5, y=2026):
        return UTCTimestamp(datetime(y, m, d, tzinfo=UTC))

    profile = pp.PricingPeriodProfile("SYN", "UTC", published_at=utc(d=1), recorded_at=utc(d=1),
                                      monthly_resolution="calendar", default_weighting_method="fixing_count",
                                      verification_status="synthetic")
    context = pp.PricingPeriodContext(reference_timestamp=utc(), as_of=utc(), period_profile=profile, strict=False,
                                      benchmark_id="BM")
    return pp.resolve_pricing_period(YearMonth(2027, 2), context=context)


PERIOD = _period()
CLOCK = (time(16, 30),)
HOLIDAY_CAL = BusinessDayCalendar(holidays=frozenset({date(2027, 2, 15)}))


class TestAveragingBases:
    @pytest.mark.parametrize(("basis", "options", "count"), [
        ("calendar_days", {}, 28),
        ("business_days", {"calendar": HOLIDAY_CAL}, 19),
        ("publication_days", {"calendar": AssessmentSeriesSpec(
            provider_id="PLATTS", series_id="S", benchmark_id="BM", timezone="UTC",
            local_publication_time=time(16, 30), holidays=frozenset({date(2027, 2, 16)}))}, 19),
        ("delivery_days", {"delivery_dates": (date(2027, 2, 3), date(2027, 2, 4), date(2027, 2, 5))}, 3),
        ("pricing_window", {"calendar": HOLIDAY_CAL, "window": TimeInterval(
            UTCTimestamp(datetime(2027, 2, 1, tzinfo=UTC)), UTCTimestamp(datetime(2027, 2, 8, tzinfo=UTC)))}, 5),
    ])
    def test_eligible_days(self, basis, options, count) -> None:
        terms = p.basis_average(PERIOD, basis, benchmark_id="BM", local_times=CLOCK, **options, **QUOTE)
        assert terms.parameters["averaging_basis"] == basis
        assert len(p.get_fixings(terms)) == count

    def test_explicit_schedule_and_required_calendars(self) -> None:
        schedule = fs.generate_fixing_schedule(PERIOD, frequency="calendar", benchmark_id="BM", local_times=CLOCK)
        terms = p.basis_average(PERIOD, "fixing_schedule", benchmark_id="BM", schedule=schedule, **QUOTE)
        assert len(p.get_fixings(terms)) == 28
        for basis in ("business_days", "trading_days"):
            with pytest.raises(ForwardValidationError, match="calendar"):
                p.basis_average(PERIOD, basis, benchmark_id="BM", local_times=CLOCK, **QUOTE)
        with pytest.raises(ForwardValidationError, match="publication"):
            p.basis_average(PERIOD, "publication_days", benchmark_id="BM", local_times=CLOCK, calendar=HOLIDAY_CAL,
                            **QUOTE)
        with pytest.raises(ForwardValidationError, match="flow_average"):
            p.basis_average(PERIOD, "flow_intervals", benchmark_id="BM", **QUOTE)

    def test_flow_intervals_weight_by_duration_or_volume(self) -> None:
        start = UTCTimestamp(datetime(2027, 1, 2, tzinfo=UTC))
        mid = UTCTimestamp(datetime(2027, 1, 2, 6, tzinfo=UTC))
        end = UTCTimestamp(datetime(2027, 1, 3, tzinfo=UTC))
        flows = [p.FlowInterval(A, TimeInterval(start, mid), volume=300), p.FlowInterval(B, TimeInterval(mid, end), volume=100)]
        assert resolve(p.flow_average(flows, **QUOTE)).unit_price == 65  # 6h at 80, 18h at 60
        assert resolve(p.flow_average(flows, weighting="volume", **QUOTE)).unit_price == 75
        with pytest.raises(ForwardValidationError):
            p.flow_average([p.FlowInterval(A, TimeInterval(start, mid))], weighting="volume", **QUOTE)


DUE = NOW - 3 * DAY
D1, D2, D3 = (fixing(f"D{i}", TRADE + i * DAY, publication=DUE) for i in (1, 2, 3))
PARTIAL_RECORDS = (observation(D1, 80), observation(D3, 60))


class TestAverageDetermination:
    def test_missing_fixing_stays_unresolved_by_default(self) -> None:
        terms = p.average_price([D1, D2, D3], **QUOTE)
        result = p.determine_average(terms, context=CTX, observations=PARTIAL_RECORDS)
        assert result.status is p.AverageStatus.PARTIAL
        assert result.unit_price is None and result.running_price == 70
        assert "D2" in result.outstanding

    def test_previous_fixing_and_exclusion_fallbacks(self) -> None:
        terms = p.average_price([D1, D2, D3], **QUOTE)
        previous = p.determine_average(terms, fallback=p.AverageFallbackPolicy(method="previous_fixing"),
                                       context=CTX, observations=PARTIAL_RECORDS)
        assert previous.is_final
        assert previous.unit_price == pytest.approx(Decimal(220) / 3)
        assert [(f.name, f.filled_from) for f in previous.fallbacks] == [("D2", "D1")]
        excluded = p.determine_average(terms, fallback=p.AverageFallbackPolicy(method="exclude"),
                                       context=CTX, observations=PARTIAL_RECORDS)
        assert excluded.unit_price == 70 and excluded.accepted_weight == 2

    def test_fallback_limits_and_timing(self) -> None:
        terms = p.average_price([D1, D2, D3], **QUOTE)
        limited = p.determine_average(terms, fallback=p.AverageFallbackPolicy(method="exclude", max_missing=0),
                                      context=CTX, observations=PARTIAL_RECORDS)
        assert limited.unit_price is None and "average_fallback_limit" in limited.outstanding
        early = ForwardContext(as_of=DUE - DAY)
        not_due = p.determine_average(terms, fallback=p.AverageFallbackPolicy(method="exclude"),
                                      context=early, observations=())
        assert not_due.status is p.AverageStatus.UNRESOLVED
        undated = p.average_price([A, fixing("C", TRADE + 3 * DAY)], **QUOTE)
        policy = p.AverageFallbackPolicy(method="exclude", applies_after=NOW - DAY)
        assert p.determine_average(undated, fallback=policy, context=CTX, observations=RECORDS[:1]).unit_price == 80
        assert p.determine_average(undated, fallback=replace(policy, applies_after=NOW + DAY), context=CTX,
                                   observations=RECORDS[:1]).unit_price is None

    def test_final_price_keeps_adjustments_and_bounds(self) -> None:
        terms = p.average_price([D1, D2, D3], adjustments=[p.PriceAdjustment("commercial", 2, "fee")], cap_price=71,
                                **QUOTE)
        result = p.determine_average(terms, fallback=p.AverageFallbackPolicy(method="exclude"), context=CTX,
                                     observations=PARTIAL_RECORDS)
        assert result.running_price == 70 and result.unit_price == 71

    def test_revised_average_after_correction(self) -> None:
        b = replace(B, revision_policy="latest_available")
        terms = p.average_price([A, b], **QUOTE)
        first = p.determine_average(terms, context=CTX, observations=RECORDS)
        assert first.unit_price == 70
        corrected = observation(b, 64, observation_id="B-2", supersedes_id="B", status="corrected",
                                published_at=NOW - DAY / 2, revision_id="2")
        revision = p.revise_average(first, terms, context=CTX, observations=(*RECORDS, corrected))
        assert revision.changed_fixings == ("B",)
        assert (revision.difference, revision.amount_for(1000)) == (2, 2000)
        with pytest.raises(ForwardValidationError, match="final"):
            p.revise_average(p.determine_average(terms, context=CTX, observations=RECORDS[:1]), terms, context=CTX)

    def test_cash_settled_average_forward(self) -> None:
        # C = Q (sum w_i S_i / sum w_i - K) for the long
        cash = c.cash_settled(instrument(p.fixed_price(68, **QUOTE)), reference=p.average_price([A, B], **QUOTE),
                              direction="buy")
        assert cash.resolve(CTX, observations=RECORDS).balance.amount == 1000 * (70 - 68)


# --------------------------------------------------------------------------- 7.3 basis


class TestBasis:
    def test_cash_settled_basis_forward_example(self) -> None:
        # Realised basis $7.00/bbl against a contracted $5.00 on 10,000 bbl: the long receives $20,000.
        ref_a, ref_b = fixing("BRENT", TRADE + DAY), fixing("WTI", TRADE + DAY)
        records = (observation(ref_a, "82.50"), observation(ref_b, "75.50"))
        cash = c.cash_settled(instrument(p.fixed_price(5, **QUOTE), 10000),
                              reference=p.basis_price(ref_a, ref_b, **QUOTE), direction="buy")
        result = cash.resolve(CTX, observations=records)
        assert result.reference.unit_price == 7
        assert result.balance.amount == 20000

    def test_legs_in_different_units_need_an_agreed_conversion(self) -> None:
        tonne = fixing("FO", TRADE + DAY)
        records = (RECORDS[0], observation(tonne, "513.10", unit="USD/t"))
        leg = p.indexed_price(tonne, currency="USD", quotation_unit="USD/t")
        missing = p.basis_price(p.indexed_price(A, **QUOTE), leg, **QUOTE)
        with pytest.raises(ForwardValidationError, match="QuotationConversion"):
            p.resolve_forward_price(missing, context=CTX, observations=records)
        density = p.QuotationConversion(from_unit="t", to_unit="bbl", factor="7.33", reference="agreed density")
        agreed = p.basis_price(p.indexed_price(A, **QUOTE), leg, pay_conversion=density, **QUOTE)
        assert p.resolve_forward_price(agreed, context=CTX, observations=records).unit_price == pytest.approx(10)
        with pytest.raises(ForwardValidationError):
            p.QuotationConversion(from_unit="t", to_unit="bbl", factor=0, reference="x")


# --------------------------------------------------------------------------- 7.5 escalation


class TestEscalation:
    def test_factor_cap_and_floor(self) -> None:
        capped = p.escalating_price(100, annual_rate=Decimal(".10"), years=2, factor_cap=Decimal("1.15"), **QUOTE)
        assert p.resolve_forward_price(capped).unit_price == 115
        floored = p.escalating_price(100, factors=[("cpi", 100, 1)], factor_floor=Decimal(".95"), **QUOTE)
        assert p.resolve_forward_price(floored, parameters={"cpi": 90}).unit_price == 95
        with pytest.raises(ForwardValidationError):
            p.escalating_price(100, annual_rate=Decimal(".1"), years=1, factor_floor=2, factor_cap=1, **QUOTE)
