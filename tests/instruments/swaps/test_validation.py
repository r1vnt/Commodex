"""Swap validation (section 21): four kinds of finding, the 21.1 categories and the 21.2 exceptions."""

from __future__ import annotations

import sys
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.cashflows.schedules.frequencies import (
    FrequencySpec,
    ScheduleFrequency,
)
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.enums import FeatureKind, FeeKind
from commodex.instruments.swaps.exceptions import (
    BenchmarkUnavailableError,
    IncompatibleLegUnitsError,
    IncompleteAverageError,
    InvalidElectionError,
    InvalidSwapAmendmentError,
    InvalidSwapContractError,
    InvalidSwapFeatureError,
    InvalidSwapScheduleError,
    InvalidSwapTermsError,
    MissingCommonPricingRuleError,
    MissingCurrencyRuleError,
    MissingFixingError,
    MissingProductionVolumeError,
    PartialAverageError,
    SwapError,
    SwapResolutionError,
    SwapValidationError,
    UnresolvedNettingGroupError,
)
from commodex.instruments.swaps.features.elections import FeatureElection
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.lifecycle import SwapVersionHistory, amend_volume
from commodex.instruments.swaps.resolution import SwapResolutionInputs, resolve_swap
from commodex.instruments.swaps.settlement import netting_groups
from commodex.instruments.swaps.terms import SwapFeature, SwapFee
from commodex.instruments.swaps.validation import (
    FindingKind,
    ValidationCategory,
    validate_amendment,
    validate_elections,
    validate_netting,
    validate_resolution,
    validate_swap,
)

sys.path.insert(0, str(Path(__file__).parent))
from test_settlement import fixings, month, swap

BOOKED = datetime(2026, 12, 1, tzinfo=UTC)


def categories(report) -> list[str]:
    return [f.category.value for f in report.findings]


def mutate(record, **fields):
    """Change a constructed record in place, as a record built by other means might arrive."""
    for name, value in fields.items():
        object.__setattr__(record, name, value)
    return record


class TestExceptions:
    @pytest.mark.parametrize("error", [IncompatibleLegUnitsError, MissingCurrencyRuleError,
                                       MissingCommonPricingRuleError, InvalidSwapAmendmentError, InvalidElectionError,
                                       InvalidSwapScheduleError])
    def test_validation_errors(self, error) -> None:
        assert issubclass(error, SwapValidationError) and issubclass(error, SwapError)

    @pytest.mark.parametrize("error", [MissingFixingError, IncompleteAverageError, UnresolvedNettingGroupError,
                                       BenchmarkUnavailableError, MissingProductionVolumeError])
    def test_resolution_errors(self, error) -> None:
        assert issubclass(error, SwapResolutionError) and not issubclass(error, SwapValidationError)

    def test_an_incomplete_average_is_a_partial_average_error(self) -> None:
        assert issubclass(IncompleteAverageError, PartialAverageError)


class TestSwapTerms:
    def test_a_plain_swap_is_valid_and_complete(self) -> None:
        report = validate_swap(swap(instrument_id="V-1"))
        assert report.valid and report.complete

    def test_a_swap_paid_by_one_side_only_is_invalid_unless_an_upfront_explains_it(self) -> None:
        s = swap(instrument_id="V-2")
        floating = s.leg("FLOATING")
        mutate(floating, payer=s.leg("FIXED").payer, receiver=s.leg("FIXED").receiver)
        report = validate_swap(s)
        assert categories(report) == ["structure"] and not report.valid
        with pytest.raises(InvalidSwapContractError, match="No leg is paid by floating_payer"):
            report.raise_for_errors()
        upfront = SwapFee(fee_id="UP", kind=FeeKind.UPFRONT, payer="floating_payer", receiver="fixed_payer",
                          amount=D(1_000_000), currency="USD", payment_date=date(2027, 1, 5))
        mutate(s, fees=(upfront,))
        assert validate_swap(s).valid

    def test_gaps_and_overlaps_between_periods_are_reported(self) -> None:
        s = swap(instrument_id="V-3")
        jan, feb, mar = s.periods("FIXED")
        periods = dict(s._periods)
        periods[s.leg("FIXED").leg_id] = (jan, replace(feb, accrual_start=date(2027, 2, 3)),
                                          replace(mar, accrual_start=date(2027, 2, 25)))
        mutate(s, _periods=periods)
        messages = [f.message for f in validate_swap(s).in_category("dates")]
        assert any("2 day(s) uncovered" in m for m in messages) and any("Overlaps" in m for m in messages)

    def test_an_explicitly_listed_schedule_may_leave_gaps_but_never_overlap(self) -> None:
        s = swap(instrument_id="V-3B")
        jan, feb, mar = s.periods("FIXED")
        periods = dict(s._periods)
        periods[s.leg("FIXED").leg_id] = (jan, replace(feb, accrual_start=date(2027, 2, 3)),
                                          replace(mar, accrual_start=date(2027, 2, 25)))
        mutate(s, _periods=periods)
        fixed = s.leg("FIXED")
        listed = FrequencySpec(frequency=ScheduleFrequency.IRREGULAR, explicit_dates=(date(2027, 2, 3), date(2027, 2, 25)))
        mutate(fixed, schedule=replace(fixed.schedule, frequency=listed))
        messages = [f.message for f in validate_swap(s).in_category("dates")]
        assert not any("uncovered" in m for m in messages) and any("Overlaps" in m for m in messages)

    def test_units_that_need_an_unstated_factor_are_incompatible(self) -> None:
        s = swap(instrument_id="V-4")
        fixed = s.leg("FIXED")
        mutate(fixed, quantity_rule=replace(fixed.quantity_rule, unit="MMBtu"))
        report = validate_swap(s)
        assert categories(report) == ["units"]
        with pytest.raises(IncompatibleLegUnitsError, match="physical factor"):
            report.raise_for_errors()

    def test_a_currency_change_without_a_rule_is_reported(self) -> None:
        s = swap(instrument_id="V-5")
        mutate(s.leg("FLOATING"), payment_currency="EUR")
        report = validate_swap(s)
        assert ValidationCategory.CURRENCY in {f.category for f in report.findings}
        with pytest.raises(MissingCurrencyRuleError):
            report.raise_for_errors()

    def test_a_ceased_benchmark_needs_a_fallback(self) -> None:
        s = swap(instrument_id="V-6")
        report = validate_swap(s, cessations={"SYN.DATED": date(2027, 2, 15)})
        assert categories(report) == ["references"]
        with pytest.raises(BenchmarkUnavailableError, match="ceases after 2027-02-15"):
            report.raise_for_errors()
        assert validate_swap(s, cessations={"SYN.DATED": date(2027, 2, 15)},
                             fallback_terms={"SYN.DATED": object()}).complete
        assert validate_swap(s, cessations={"SYN.DATED": date(2027, 12, 31)}).complete

    def test_several_averaged_references_need_a_common_pricing_rule(self) -> None:
        s = swap(instrument_id="V-7")
        mutate(s.conventions, common_pricing=None)
        floating = s.leg("FLOATING")
        second = replace(floating.price_rule.benchmarks[0], benchmark_id="SYN.OTHER")
        mutate(floating, price_rule=replace(floating.price_rule, benchmarks=(*floating.price_rule.benchmarks, second),
                                            weights=(D("0.5"), D("0.5")), reference_type="basket"))
        report = validate_swap(s)
        assert "averaging" in categories(report)
        with pytest.raises(MissingCommonPricingRuleError):
            report.raise_for_errors()


class TestAmendments:
    def history(self) -> SwapVersionHistory:
        return SwapVersionHistory.start(swap(instrument_id="AM-1", termination_date=date(2027, 12, 31)),
                                        recorded_at=BOOKED)

    def test_an_amendment_through_the_lifecycle_keeps_determined_periods(self) -> None:
        h = self.history()
        st = h.determine(fixings({1: "78", 2: "66"}), as_of=date(2027, 3, 1))
        h2 = amend_volume(h, st, quantity="12000", effective_date=date(2027, 3, 1),
                          recorded_at=datetime(2027, 3, 1, tzinfo=UTC), amendment_id="VOL-1")
        assert validate_amendment(h.instrument, h2.instrument, st).complete

    def test_changing_a_determined_period_is_refused(self) -> None:
        h = self.history()
        st = h.determine(fixings({1: "78", 2: "66"}), as_of=date(2027, 3, 1))
        rewritten = swap(instrument_id="AM-1", termination_date=date(2027, 12, 31), quantity="12000", version=2)
        report = validate_amendment(h.instrument, rewritten, st)
        assert report.in_category("amendments") and not report.valid
        with pytest.raises(InvalidSwapAmendmentError, match="quantity"):
            report.raise_for_errors()

    def test_a_version_must_move_forward(self) -> None:
        h = self.history()
        report = validate_amendment(h.instrument, h.instrument, ())
        assert [f.message for f in report.findings] == ["Version 1 does not follow 1"]


class TestNetting:
    def test_engine_groups_pass_and_a_tampered_group_is_caught(self) -> None:
        s = swap(instrument_id="N-1")
        resolved = resolve_swap(s, SwapContext(as_of=datetime(2027, 2, 16, 18, tzinfo=UTC)),
                                SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(
                                    month(1) + month(2)[:12], D(78))})))
        groups = netting_groups(s, amounts=tuple(p.amount for p in resolved.periods if p.amount is not None))
        assert validate_netting(groups).complete
        payable = next(g for g in groups if g.payable)
        open_group = next(g for g in groups if not g.payable)
        forged = replace(payable, lines=open_group.lines)
        report = validate_netting([forged])
        assert report.of(FindingKind.CONFLICTING)
        with pytest.raises(UnresolvedNettingGroupError):
            report.raise_for_errors()


class TestResolution:
    def test_a_future_fixing_is_unresolved_but_a_late_one_is_missing(self) -> None:
        s = swap(instrument_id="R-1")
        inputs = SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(month(1)[:-3], D(78))}))
        resolved = resolve_swap(s, SwapContext(as_of=datetime(2027, 1, 20, 18, tzinfo=UTC)), inputs)
        report = validate_resolution(resolved)
        assert report.valid and not report.of(FindingKind.MISSING_DATA)  # January not over: still to come
        late = resolve_swap(s, SwapContext(as_of=datetime(2027, 2, 16, 18, tzinfo=UTC)), inputs)
        report = validate_resolution(late)
        assert report.of(FindingKind.MISSING_DATA) and report.of(FindingKind.UNRESOLVED) and report.valid
        report.raise_for_errors()  # missing data is not an invalid contract
        with pytest.raises(MissingFixingError, match="3 fixing"):
            report.raise_for_missing()


class TestElections:
    """Valid, late, missing and conflicting elections; see also test_scenarios for the extendible swap."""

    RIGHT = SwapFeature(feature_id="VOL", kind=FeatureKind.VOLUME_RIGHTS, holder="floating_payer",
                        terms={"minimum": "8000", "maximum": "12000", "notice_deadline": "2027-01-25",
                               "notice_time": "17:00", "notice_timezone": "Europe/London"})

    def elect(self, quantity, day=20, by="floating_payer", hour=12, minute=0, month=1, right="VOL"):
        return FeatureElection(feature_id=right, decided_by=by, decision="quantity",
                               made_at=datetime(2027, month, day, hour, minute, tzinfo=UTC),
                               details={"quantity": quantity})

    def test_a_valid_volume_election_has_no_finding(self) -> None:
        s = swap(instrument_id="V-EL1", features=(self.RIGHT,))
        assert validate_elections(s, (self.elect("11000"),), known_at=datetime(2027, 1, 26, tzinfo=UTC)).findings == ()

    def test_out_of_range_late_and_wrong_party_elections_are_invalid_terms(self) -> None:
        s = swap(instrument_id="V-EL2", features=(self.RIGHT,))
        cutoff = datetime(2027, 1, 30, tzinfo=UTC)
        for election, reason in ((self.elect("15000"), "outside the permitted 8000"),
                                 (self.elect("10000", day=27), "after the deadline 2027-01-25 17:00 Europe/London"),
                                 (self.elect("10000", by="fixed_payer"), "floating_payer holds it")):
            report = validate_elections(s, (election,), known_at=cutoff)
            assert [f.kind for f in report.problems] == [FindingKind.INVALID_TERMS], reason
            assert reason in report.problems[0].message
            with pytest.raises(InvalidElectionError):
                report.raise_for_errors()

    def test_the_deadline_is_an_exact_local_time(self) -> None:
        winter = swap(instrument_id="V-EL5", features=(self.RIGHT,))
        on_time, late = self.elect("9000", day=25, hour=16, minute=59), self.elect("9000", day=25, hour=17, minute=1)
        cutoff = datetime(2027, 1, 26, tzinfo=UTC)
        assert validate_elections(winter, (on_time,), known_at=cutoff).findings == ()  # London is UTC in January
        assert validate_elections(winter, (late,), known_at=cutoff).of(FindingKind.INVALID_TERMS)
        summer_right = SwapFeature(feature_id="SUM", kind=FeatureKind.VOLUME_RIGHTS, holder="floating_payer",
                                   terms={**self.RIGHT.terms, "notice_deadline": "2027-07-15"})
        summer = swap(instrument_id="V-EL6", features=(summer_right,))
        # 17:00 in London during British Summer Time is 16:00 UTC: 16:30 UTC is already late.
        report = validate_elections(summer, (self.elect("9000", month=7, day=15, hour=16, minute=30, right="SUM"),),
                                    known_at=datetime(2027, 7, 16, tzinfo=UTC))
        assert [f.kind for f in report.problems] == [FindingKind.INVALID_TERMS]
        assert "lapsed" in report.notes[0].message  # a late election leaves the right unexercised

    def test_missing_before_the_deadline_is_unresolved_and_after_it_lapses_on_the_record(self) -> None:
        s = swap(instrument_id="V-EL3", features=(self.RIGHT,))
        assert validate_elections(s, (), known_at=datetime(2027, 1, 10, tzinfo=UTC)).of(FindingKind.UNRESOLVED)
        lapsed = validate_elections(s, (), known_at=datetime(2027, 1, 26, tzinfo=UTC))
        assert lapsed.complete and lapsed.valid  # the default applies: nothing is wrong or missing
        (note,) = lapsed.notes
        assert "lapsed" in note.message and "the contracted quantity applies" in note.message
        assert "2027-01-25 17:00 Europe/London" in note.message

    def test_a_date_deadline_needs_a_time_zone_from_the_feature_or_the_swap(self) -> None:
        from commodex.instruments.swaps.conventions import SwapConventions

        bare = SwapFeature(feature_id="VOL", kind=FeatureKind.VOLUME_RIGHTS, holder="floating_payer",
                           terms={"minimum": "8000", "maximum": "12000", "notice_deadline": "2027-01-25",
                                  "notice_time": "17:00"})
        with pytest.raises(InvalidSwapFeatureError, match="needs a time zone"):
            swap(instrument_id="V-EL7", features=(bare,))
        s = swap(instrument_id="V-EL7", features=(bare,),
                 conventions=SwapConventions(notice_timezone="America/New_York"))
        (feature,) = s.features
        assert feature.terms["notice_timezone"] == "America/New_York"  # written onto the feature for every reader
        # 17:00 in New York in January is 22:00 UTC.
        on_time = validate_elections(s, (self.elect("10000", day=25, hour=21, minute=59),),
                                     known_at=datetime(2027, 1, 26, tzinfo=UTC))
        late = validate_elections(s, (self.elect("10000", day=25, hour=22, minute=1),),
                                  known_at=datetime(2027, 1, 26, tzinfo=UTC))
        assert on_time.complete and on_time.notes == ()
        assert late.of(FindingKind.INVALID_TERMS)
        with pytest.raises(InvalidSwapTermsError, match="unknown notice time zone"):
            SwapConventions(notice_timezone="Mars/Olympus")

    def test_an_unreadable_notice_time_zone_or_time_is_refused_when_the_feature_is_built(self) -> None:
        with pytest.raises(InvalidSwapFeatureError, match="unknown notice time zone"):
            SwapFeature(feature_id="VOL", kind=FeatureKind.VOLUME_RIGHTS, holder="floating_payer",
                        terms={**self.RIGHT.terms, "notice_timezone": "Mars/Olympus"})
        with pytest.raises(InvalidSwapFeatureError):
            SwapFeature(feature_id="VOL", kind=FeatureKind.VOLUME_RIGHTS, holder="floating_payer",
                        terms={**self.RIGHT.terms, "notice_time": "25:99"})

    def test_two_different_valid_elections_conflict(self) -> None:
        s = swap(instrument_id="V-EL4", features=(self.RIGHT,))
        report = validate_elections(s, (self.elect("9000"), self.elect("11000", day=21)),
                                    known_at=datetime(2027, 1, 22, tzinfo=UTC))
        assert [f.kind for f in report.findings] == [FindingKind.CONFLICTING]
