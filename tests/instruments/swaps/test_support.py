"""Swap factory, registry and support modules: normalisation, serialisation, fingerprints, batch, fixing cache."""

from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.base.parties import PartyReference, PartyRole
from commodex.instruments.base.support.units import (
    normalise_unit as shared_normalise_unit,
)
from commodex.instruments.cashflows.schedules.frequencies import ScheduleFrequency
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.futures.normalisation import (
    normalise_unit as futures_normalise_unit,
)
from commodex.instruments.swaps.adapters.forward_strips import (
    StripSettlement,
    forward_strip_swap,
)
from commodex.instruments.swaps.base import SwapTrade
from commodex.instruments.swaps.batch import (
    MEASURES,
    SwapRequest,
    clear_fixing_cache,
    fixing_cache_stats,
    money_totals,
    payable_totals,
    resolve_swaps,
)
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.exceptions import (
    SwapRegistryLookupError,
    SwapSerialisationError,
    SwapValidationError,
    UnsupportedSwapTypeError,
)
from commodex.instruments.swaps.factory import SwapFactory
from commodex.instruments.swaps.fingerprinting import (
    economic_identity,
    fingerprint_leg,
    fingerprint_period,
    fingerprint_swap,
    trade_identity,
)
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.normalisation import (
    normalise_benchmark,
    normalise_frequency,
    normalise_role,
    normalise_unit,
)
from commodex.instruments.swaps.quantities.rates import EligibleHours
from commodex.instruments.swaps.registry import (
    SECTORS,
    SwapEntryKind,
    SwapRegistry,
    default_registry,
    sector_preset,
)
from commodex.instruments.swaps.resolution import SwapResolutionInputs, resolve_swap
from commodex.instruments.swaps.schedules.fixing_cache import (
    UNCACHEABLE,
    FixingScheduleCache,
    calendar_version,
    fixing_schedule_cache,
    use_fixing_cache,
)
from commodex.instruments.swaps.sectors.power import PowerSwap
from commodex.instruments.swaps.serialisation import SCHEMA_VERSION, from_json, to_json
from commodex.instruments.swaps.types import LegSchedule
from commodex.instruments.swaps.versioning import migrations

sys.path.insert(0, str(Path(__file__).parent))
from test_sectors import ONE_DAY, POWER, PWR, UTC_DAY
from test_settlement import BRENT, DATED, DATES, MONTHLY, SPEC, month, swap

PRODUCER, BANK = PartyReference(party_id="SYN.PRODUCER"), PartyReference(party_id="SYN.BANK")
DAILY = LegSchedule(frequency="daily", payment_lag=PaymentLag(offset=2), day_boundary=UTC_DAY)


def at(m: int, d: int) -> datetime:
    return datetime(2027, m, d, 18, tzinfo=UTC)


def full_q1(value="78") -> SwapResolutionInputs:
    return SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(month(1) + month(2) + month(3),
                                                                                       D(value))}))


def trade_of(s, trade_id="T-SUP") -> SwapTrade:
    return SwapFactory.trade(s, trade_id=trade_id, executed_at=datetime(2026, 12, 15, 15, tzinfo=UTC),
                             parties={"floating_payer": PRODUCER, "fixed_payer": BANK})


class TestFactory:
    def test_fixed_floating_delegates_to_the_contract_builder(self) -> None:
        terms = {"instrument_id": "F-1", **DATES, "termination_date": date(2027, 3, 31), "commodity": BRENT,
                 "benchmark": DATED, "currency": "USD", "schedule": MONTHLY, "fixed_price": "70",
                 "quantity": "10000", "unit": "bbl"}
        assert SwapFactory.fixed_floating(**terms) == swap(instrument_id="F-1")

    def test_contract_for_difference_needs_a_known_kind(self) -> None:
        with pytest.raises(SwapValidationError, match="strike_price"):
            SwapFactory.contract_for_difference(kind="vanilla")

    def test_sector_by_name_works_on_the_class_and_on_a_bound_factory(self) -> None:
        peak = EligibleHours(name="SYN peak", hours=((8, 20),))
        s = swap(instrument_id="PK-1", **ONE_DAY, commodity=POWER, benchmark=PWR, schedule=DAILY, quantity="1",
                 unit="MWh")
        wrapped = SwapFactory.sector("power.peak", s, eligible_hours=peak)
        assert isinstance(wrapped, PowerSwap) and wrapped.product.value == "peak"
        assert SwapFactory(default_registry()).sector("power.peak", s, eligible_hours=peak) == wrapped
        with pytest.raises(SwapValidationError, match="fixed by this sector name"):
            SwapFactory.sector("power.peak", s, product="base", eligible_hours=peak)

    def test_trade_maps_roles_to_parties(self) -> None:
        t = trade_of(swap(instrument_id="F-2"))
        assert t.parties[PartyRole.FIXED_PAYER] == BANK

    def test_a_product_id_needs_a_bound_registry(self) -> None:
        with pytest.raises(SwapValidationError, match="bound to a registry"):
            SwapFactory.from_product("SYN.PRODUCT", instrument_id="X", trade_date=date(2026, 12, 1),
                                     effective_date=date(2027, 1, 1), termination_date=date(2027, 3, 31), legs=())


class TestForwardStrips:
    def settlements(self, prices=("70", "70", "70"), quantities=("10000",) * 3):
        return [StripSettlement(reference=f"FWD-{m}", period_start=date(2027, m, 1),
                                period_end=month(m)[-1].replace(day={1: 31, 2: 28, 3: 31}[m]),
                                fixed_price=p, quantity=q) for m, p, q in zip((1, 2, 3), prices, quantities)]

    def test_a_strip_of_monthly_forwards_becomes_one_swap_that_settles_the_same(self) -> None:
        restated = SwapFactory.from_forward_strip(self.settlements(), instrument_id="STRIP-1", specification=SPEC,
                                                  trade_date=date(2026, 12, 1), commodity=BRENT, benchmark=DATED,
                                                  currency="USD", unit="bbl")
        assert restated.source_references == ("FWD-1", "FWD-2", "FWD-3")
        resolved = resolve_swap(restated.swap, SwapContext(as_of=at(4, 30)), full_q1())
        floating = sum(p.gross_amount for p in resolved.periods if p.leg_id == "FLOATING")
        fixed = sum(p.gross_amount for p in resolved.periods if p.leg_id == "FIXED")
        assert floating - fixed == D(3) * D(10000) * D(8)

    def test_a_gap_between_forwards_is_refused(self) -> None:
        settlements = self.settlements()
        with pytest.raises(SwapValidationError):
            forward_strip_swap([settlements[0], settlements[2]], instrument_id="STRIP-2", specification=SPEC,
                               trade_date=date(2026, 12, 1), commodity=BRENT, benchmark=DATED, currency="USD",
                               unit="bbl")


class TestRegistry:
    def test_every_sector_class_is_registered_with_the_power_aliases(self) -> None:
        assert {"power.base", "power.peak", "power.off_peak", "oil.crude"} <= set(SECTORS)
        assert sector_preset("power.peak").sector_class is PowerSwap

    def test_an_unknown_sector_is_refused(self) -> None:
        with pytest.raises(SwapRegistryLookupError):
            sector_preset("power.imaginary")

    def test_products_register_and_resolve_through_a_bound_factory(self) -> None:
        registry = SwapRegistry()
        assert SwapEntryKind.PRODUCT in registry.entry_kinds
        with pytest.raises(SwapValidationError):
            registry.register(SwapEntryKind.PRODUCT, "SYN.BAD", object())


class TestNormalisation:
    def test_units_are_shared_with_futures(self) -> None:
        assert normalise_unit(" Barrels ") == futures_normalise_unit("barrels") == shared_normalise_unit("bbl")
        assert normalise_unit("MWh") == "MWh" and normalise_unit("custom unit") == "custom unit"

    @pytest.mark.parametrize(("spelling", "expected"), [
        ("Monthly", ScheduleFrequency.MONTHLY), ("1M", ScheduleFrequency.MONTHLY), ("Q", ScheduleFrequency.QUARTERLY),
        ("semi-annual", ScheduleFrequency.SEMI_ANNUAL), ("yearly", ScheduleFrequency.ANNUAL),
    ])
    def test_frequency_spellings(self, spelling, expected) -> None:
        assert normalise_frequency(spelling) is expected

    def test_an_unknown_frequency_is_refused(self) -> None:
        with pytest.raises(SwapValidationError, match="seasonal"):
            normalise_frequency("winter")

    def test_roles_accept_spellings_but_refuse_directions(self) -> None:
        assert normalise_role("Fixed Payer") is PartyRole.FIXED_PAYER
        assert normalise_role("fixed-price payer") is PartyRole.FIXED_PAYER
        with pytest.raises(SwapValidationError, match="direction"):
            normalise_role("buy")

    def test_benchmarks_keep_id_case_and_refuse_conflicts(self) -> None:
        ref = normalise_benchmark("  SYN.Dated ", currency="usd", unit="barrels")
        assert (ref.benchmark_id, ref.currency, ref.unit) == ("SYN.Dated", "USD", "bbl")
        assert normalise_benchmark({"benchmark_id": "SYN.DATED", "unit": "bbl"}, currency="USD") == DATED
        with pytest.raises(SwapValidationError, match="states currency"):
            normalise_benchmark(DATED, currency="EUR")


class TestSerialisationAndFingerprints:
    def test_swaps_and_trades_round_trip_losslessly(self) -> None:
        s = swap(instrument_id="SER-1")
        t = trade_of(s)
        assert from_json(to_json(s)) == s
        assert from_json(to_json(t)) == t
        assert SCHEMA_VERSION == "swaps/1" and isinstance(migrations(), type(migrations()))

    def test_resolved_results_round_trip(self) -> None:
        resolved = resolve_swap(swap(instrument_id="SER-2"), SwapContext(as_of=at(4, 30)), full_q1())
        assert from_json(to_json(resolved)) == resolved

    def test_tampered_documents_are_refused(self) -> None:
        text = to_json(swap(instrument_id="SER-3")).replace('"70"', '"71"', 1)
        with pytest.raises(SwapSerialisationError):
            from_json(text)

    def test_economic_identity_ignores_booking_but_not_terms(self) -> None:
        a, b = swap(instrument_id="ID-A"), swap(instrument_id="ID-B")
        assert economic_identity(a) == economic_identity(b) and economic_identity(a).startswith("SWP-")
        assert fingerprint_swap(a) != fingerprint_swap(b)
        assert economic_identity(swap(instrument_id="ID-C", fixed_price="71")) != economic_identity(a)

    def test_trade_identity_depends_on_the_parties(self) -> None:
        t = trade_of(swap(instrument_id="ID-D"))
        same = trade_of(swap(instrument_id="ID-E"), trade_id="T-OTHER")
        other = replace(t, parties={"floating_payer": BANK, "fixed_payer": PRODUCER})
        assert trade_identity(t) == trade_identity(same) != trade_identity(other)

    def test_legs_and_periods_have_separate_digests(self) -> None:
        s = swap(instrument_id="FP-1")
        assert fingerprint_leg(s.leg("FIXED")) != fingerprint_leg(s.leg("FLOATING"))
        assert fingerprint_period(s.periods("FIXED")[0]) != fingerprint_period(s.periods("FIXED")[1])
        with pytest.raises(UnsupportedSwapTypeError):
            fingerprint_leg(s)


class TestBatch:
    def test_batch_items_equal_individual_resolution(self) -> None:
        swaps = [swap(instrument_id=f"B-{i}", fixed_price=str(70 + i)) for i in range(3)]
        ctx = SwapContext(as_of=at(4, 30))
        items = resolve_swaps(swaps, ctx, inputs=full_q1())
        assert [i.key for i in items] == ["B-0", "B-1", "B-2"]
        assert [i.result for i in items] == [resolve_swap(s, ctx, full_q1()) for s in swaps]

    def test_payable_totals_sign_from_one_party_and_count_only_payable_groups(self) -> None:
        trades = [trade_of(swap(instrument_id=f"PT-{i}"), trade_id=f"T-{i}") for i in range(2)]
        ctx = SwapContext(as_of=at(4, 30))
        items = resolve_swaps(trades, ctx, inputs=full_q1())
        producer, failed = payable_totals(items, PRODUCER)
        bank, _ = payable_totals(items, "SYN.BANK")
        assert failed == () and producer["USD"] == D(-2) * D(3) * D(10000) * D(8) == -bank["USD"]
        early = resolve_swaps(trades, SwapContext(as_of=at(1, 20)), inputs=full_q1())
        assert payable_totals(early, PRODUCER)[0] == {}  # nothing determined yet

    def test_measures_count_unresolved_periods_and_open_requirements(self) -> None:
        items = resolve_swaps([SwapRequest(swap(instrument_id="M-1"))], SwapContext(as_of=at(2, 16)),
                              inputs=SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": {}})))
        assert MEASURES["unresolved_periods"].value_of(items[0])[0] > 0
        assert MEASURES["open_requirements"].value_of(items[0])[0] > 0
        totals, missing = money_totals(items)
        assert totals == {} and missing == ("M-1",)  # no perspective: no single net

    def test_a_failure_is_captured_per_item(self) -> None:
        items = resolve_swaps([swap(instrument_id="OK-1"), object()], SwapContext(as_of=at(4, 30)), inputs=full_q1())
        assert items[0].ok and not items[1].ok and items[1].key == "#1"


@dataclass(frozen=True)
class Calendar:
    calendar_id: str
    holidays: tuple[date, ...] = ()
    version: str | None = None

    def is_business_day(self, day: date) -> bool:
        return day.weekday() < 5 and day not in self.holidays


class TestFixingCache:
    def test_repeated_schedules_are_built_once(self) -> None:
        clear_fixing_cache()
        swaps = [swap(instrument_id=f"C-{i}") for i in range(5)]
        resolve_swaps(swaps, SwapContext(as_of=at(4, 30)), inputs=full_q1())
        stats = fixing_cache_stats()
        assert stats.misses == 3 and stats.hits >= 12  # three months, built once and reused by the other swaps

    def test_a_changed_calendar_version_or_holiday_gets_its_own_entry(self) -> None:
        plain = Calendar("SYN.CAL")
        holiday = Calendar("SYN.CAL", holidays=(date(2027, 1, 1),))
        revised = Calendar("SYN.CAL", version="2")
        keys = {calendar_version(c) for c in (plain, holiday, revised)}
        assert len(keys) == 3

    def test_the_cache_is_bounded_and_can_be_disabled(self) -> None:
        cache = FixingScheduleCache(maxsize=2)
        for i in range(3):
            cache.get_or_build(i, lambda i=i: i)
        assert cache.stats().size == 2 and cache.get_or_build(0, lambda: "rebuilt") == "rebuilt"
        off = FixingScheduleCache(enabled=False)
        off.get_or_build("k", lambda: 1)
        assert off.stats().misses == 0
        with pytest.raises(ValueError):
            FixingScheduleCache(maxsize=0)

    def test_cached_and_uncached_resolution_agree(self) -> None:
        s = swap(instrument_id="C-EQ")
        ctx = SwapContext(as_of=at(2, 16))
        inputs = SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(month(1), D(78))}))
        clear_fixing_cache()
        first = resolve_swap(s, ctx, inputs)
        assert resolve_swap(s, ctx, inputs) == first


class TestRecommendedChanges:
    def test_a_run_can_keep_its_own_cache(self) -> None:
        clear_fixing_cache()
        mine = FixingScheduleCache(maxsize=64)
        resolve_swaps([swap(instrument_id=f"OWN-{i}") for i in range(3)], SwapContext(as_of=at(4, 30)),
                      inputs=full_q1(), cache=mine, workers=2)
        assert mine.stats().misses == 3 and fixing_cache_stats().misses == 0
        with use_fixing_cache(mine):
            assert fixing_schedule_cache() is mine
        assert fixing_schedule_cache() is not mine

    def test_an_unidentifiable_calendar_is_never_cached(self) -> None:
        class Anonymous:
            def is_business_day(self, day):
                return day.weekday() < 5

        assert FixingScheduleCache.key("B", date(2027, 1, 1), date(2027, 1, 31), [Anonymous()]) is UNCACHEABLE
        assert FixingScheduleCache.key("B", date(2027, 1, 1), date(2027, 1, 31), [Calendar("ID")]) is not UNCACHEABLE

    def test_a_batch_perspective_gives_one_signed_net_per_swap(self) -> None:
        trades = [trade_of(swap(instrument_id=f"PV-{i}"), trade_id=f"T-PV-{i}") for i in range(2)]
        items = resolve_swaps(trades, SwapContext(as_of=at(4, 30)), inputs=full_q1(), perspective="floating_payer")
        totals, missing = money_totals(items)
        assert missing == () and totals["USD"] == D(-2) * D(3) * D(10000) * D(8)
        with pytest.raises(SwapValidationError, match="already report"):
            resolve_swaps(trades, SwapContext(as_of=at(4, 30)),
                          inputs=replace(full_q1(), perspective="fixed_payer"), perspective="floating_payer",
                          fail_fast=True)

    def test_nothing_payable_yet_totals_zero_in_the_swaps_currency(self) -> None:
        items = resolve_swaps([swap(instrument_id="Z-1")], SwapContext(as_of=at(1, 20)), inputs=full_q1(),
                              perspective="fixed_payer")
        assert money_totals(items) == ({"USD": D(0)}, ())
