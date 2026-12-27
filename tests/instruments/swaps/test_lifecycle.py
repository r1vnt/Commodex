"""Swap lifecycle (section 13): versions, amendments, restructuring, termination, novation, clearing, compression."""

from __future__ import annotations

import sys
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.base.parties import PartyRole
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.base.types import InstrumentReference, PartyReference
from commodex.instruments.swaps.base import SwapTrade
from commodex.instruments.swaps.enums import (
    AmendmentKind,
    ConfirmationStatus,
    ContractState,
    PeriodChange,
    PeriodPaymentState,
)
from commodex.instruments.swaps.exceptions import (
    InvalidSwapAmendmentError,
    InvalidSwapLifecycleError,
)
from commodex.instruments.swaps.lifecycle import (
    BenchmarkTransition,
    BlendAndExtend,
    PartlyFixedRule,
    PeriodKey,
    SwapVersionHistory,
    amend_price,
    amend_volume,
    blend_and_extend,
    check_contract_transition,
    clear,
    compress,
    confirm,
    convert_to_futures,
    illustrative_blended_price,
    lifecycle_state,
    novate,
    terminate_fully,
    terminate_partially,
    transition_benchmark,
)
from commodex.instruments.swaps.settlement import (
    CloseoutAmount,
    PaymentRecord,
)

sys.path.insert(0, str(Path(__file__).parent))
from test_settlement import fixings, swap

CONSUMER = PartyReference(party_id="CONSUMER")
BANK = PartyReference(party_id="BANK")
BANK_2 = PartyReference(party_id="BANK-2")
CCP = PartyReference(party_id="CCP")
BOOKED = datetime(2026, 12, 1, tzinfo=UTC)
YEAR = {"termination_date": date(2027, 12, 31), "fixed_price": "80"}


def at(month: int, day: int = 1, year: int = 2027) -> datetime:
    return datetime(year, month, day, 12, tzinfo=UTC)


def trade_for(instrument, trade_id="T-1", fixed=CONSUMER, floating=BANK) -> SwapTrade:
    return SwapTrade(trade_id=trade_id, instrument=instrument, executed_at=BOOKED,
                     parties={PartyRole.FIXED_PAYER: fixed, PartyRole.FLOATING_PAYER: floating})


def history_for(**overrides) -> SwapVersionHistory:
    s = swap(**{**YEAR, **overrides})
    return SwapVersionHistory.start(s, recorded_at=BOOKED, trade=trade_for(s))


def statuses(history, inputs=None, *, as_of, payments=()):
    return history.determine(inputs, as_of=as_of, payments=payments)


def pay(history, leg, index, amount, paid_on):
    period = history.instrument.periods(leg)[index]
    return PaymentRecord(payment_id=f"P-{leg}-{index}", leg_id=leg, period_id=period.period_id, amount=amount,
                         currency="USD", paid_on=paid_on)


def amounts(history, inputs, *, as_of, leg="FIXED", cutoff=None):
    return [s.amount.amount for s in history.determine(inputs, as_of=as_of, cutoff=cutoff) if str(s.leg_id) == leg]


# ------------------------------------------------------------------------------------- confirmation


class TestConfirmation:
    def test_matching_confirmation(self) -> None:
        h = history_for()
        result = confirm(h.trade, trade_for(swap(**YEAR), trade_id="CONF-1"), confirmation_reference="CONF-1")
        assert result.status is ConfirmationStatus.MATCHED

    def test_mismatch_names_the_exact_term(self) -> None:
        h = history_for()
        result = confirm(h.trade, trade_for(swap(**{**YEAR, "fixed_price": "80.5"})))
        assert result.status is ConfirmationStatus.MISMATCHED
        (m,) = result.mismatches
        assert m.path == "instrument.legs[FIXED].price_rule.fixed_price"
        assert (m.recorded, m.confirmed) == ("80", "80.5")

    def test_no_confirmation_is_unconfirmed_and_parties_are_compared(self) -> None:
        h = history_for()
        assert confirm(h.trade, None).status is ConfirmationStatus.UNCONFIRMED
        other = confirm(h.trade, trade_for(swap(**YEAR), floating=BANK_2))
        assert [m.path for m in other.mismatches] == ["parties[floating_payer].party_id"]


# ---------------------------------------------------------------------------------- amendment rules


class TestAmendments:
    def test_volume_amendment_changes_only_future_periods(self) -> None:
        h = history_for()
        inputs = fixings({1: "78", 2: "66"})
        st = statuses(h, inputs, as_of=date(2027, 3, 1),
                      payments=[pay(h, "FIXED", 0, "800000", date(2027, 2, 5)),
                                pay(h, "FLOATING", 0, "780000", date(2027, 2, 5))])
        h2 = amend_volume(h, st, quantity="12000", effective_date=date(2027, 3, 1), recorded_at=at(3),
                          amendment_id="VOL-1")
        v = h2.latest
        assert v.kind is AmendmentKind.VOLUME and v.version == 2
        assert PeriodKey("FIXED", "FIXED:000") in v.protected
        changed = {str(a.period_id) for a in v.affected}
        assert "FIXED:000" not in changed and "FIXED:002" in changed and "FLOATING:011" in changed
        jan, mar = (h2.instrument.periods("FIXED")[i] for i in (0, 2))
        assert (jan.quantity, mar.quantity) == (D(10000), D(12000))

    def test_partly_fixed_period_needs_a_rule(self) -> None:
        h = history_for()
        st = statuses(h, fixings({1: "78", 2: "66"}, partial={2: 8}), as_of=date(2027, 2, 12))
        with pytest.raises(InvalidSwapAmendmentError, match="FLOATING:001.*partly fixed"):
            amend_volume(h, st, quantity="12000", effective_date=date(2027, 2, 1), recorded_at=at(2, 12),
                         amendment_id="VOL-1", leg_ids=["FLOATING"])

    def test_partly_fixed_period_completes_on_old_terms(self) -> None:
        h = history_for()
        st = statuses(h, fixings({1: "78", 2: "66"}, partial={2: 8}), as_of=date(2027, 2, 12))
        h2 = amend_volume(h, st, quantity="12000", effective_date=date(2027, 2, 1), recorded_at=at(2, 12),
                          amendment_id="VOL-1", leg_ids=["FLOATING"],
                          partly_fixed=PartlyFixedRule.complete_on_old_terms())
        feb = next(a for a in h2.latest.affected if str(a.period_id) == "FLOATING:001")
        assert feb.change is PeriodChange.KEPT_ON_OLD_TERMS
        assert h2.instrument.periods("FLOATING")[1].quantity == D(10000)

    def test_partly_fixed_period_splits_at_a_stated_date(self) -> None:
        h = history_for()
        st = statuses(h, fixings({1: "78", 2: "66"}, partial={2: 8}), as_of=date(2027, 2, 12))
        h2 = amend_volume(h, st, quantity="12000", effective_date=date(2027, 2, 1), recorded_at=at(2, 12),
                          amendment_id="VOL-1", leg_ids=["FLOATING"],
                          partly_fixed=PartlyFixedRule.split_at(date(2027, 2, 15)))
        feb = next(a for a in h2.latest.affected if str(a.period_id) == "FLOATING:001")
        # February 2027 has 20 weekday fixings, 10 before the 15th: 10,000 x 10/20 + 12,000 x 10/20.
        assert (feb.change, feb.days_before_split, feb.days_total) == (PeriodChange.SPLIT, 10, 20)
        assert h2.instrument.periods("FLOATING")[1].quantity == D(11000)

    def test_inexact_split_needs_places(self) -> None:
        h = history_for()
        st = statuses(h, fixings({1: "78", 2: "66"}, partial={2: 8}), as_of=date(2027, 2, 12))
        # A fixed leg splits by calendar days: 9 of February's 28 fall before the 10th.
        with pytest.raises(InvalidSwapAmendmentError, match="not an exact decimal"):
            amend_volume(h, st, quantity="10001", effective_date=date(2027, 2, 10), recorded_at=at(2, 12),
                         amendment_id="VOL-1", leg_ids=["FIXED"],
                         partly_fixed=PartlyFixedRule.split_at(date(2027, 2, 10)))
        h2 = amend_volume(h, st, quantity="10001", effective_date=date(2027, 2, 10), recorded_at=at(2, 12),
                          amendment_id="VOL-1", leg_ids=["FIXED"],
                          partly_fixed=PartlyFixedRule.split_at(date(2027, 2, 10), places=2))
        assert h2.instrument.periods("FIXED")[1].quantity == D("10000.68")  # 10,000 x 9/28 + 10,001 x 19/28

    def test_price_amendment_and_resolution_at_an_earlier_cutoff(self) -> None:
        h = history_for()
        st = statuses(h, as_of=date(2026, 12, 15))
        h2 = amend_price(h, st, leg_id="FIXED", new_price="75", effective_date=date(2027, 7, 1),
                         recorded_at=at(1, 10), amendment_id="PX-1")
        after = amounts(h2, None, as_of=date(2026, 12, 15))
        assert after[5] == D(800000) and after[6] == D(750000)
        before = amounts(h2, None, as_of=date(2026, 12, 15), cutoff=at(1, 5))
        assert before[6] == D(800000)
        assert h2.in_force(at(1, 5)).version == 1

    def test_settled_periods_cannot_be_amended(self) -> None:
        h = history_for()
        st = statuses(h, fixings({1: "78"}), as_of=date(2027, 2, 10),
                      payments=[pay(h, "FIXED", 0, "800000", date(2027, 2, 5))])
        with pytest.raises(InvalidSwapAmendmentError, match="No period"):
            amend_price(h, [s for s in st], leg_id="FIXED", new_price="75", effective_date=date(2028, 1, 1),
                        recorded_at=at(2, 10), amendment_id="PX-1")
        h2 = amend_price(h, st, leg_id="FIXED", new_price="75", effective_date=date(2027, 1, 1),
                         recorded_at=at(2, 10), amendment_id="PX-2", partly_fixed=PartlyFixedRule.complete_on_old_terms())
        assert all(str(a.period_id) != "FIXED:000" for a in h2.latest.affected)

    def test_versions_must_follow_in_order(self) -> None:
        h = history_for()
        st = statuses(h, as_of=date(2026, 12, 15))
        with pytest.raises(InvalidSwapAmendmentError, match="recorded before"):
            amend_price(h, st, leg_id="FIXED", new_price="75", effective_date=date(2027, 7, 1),
                        recorded_at=datetime(2026, 11, 1, tzinfo=UTC), amendment_id="PX-1")


# --------------------------------------------------------------------------------- blend-and-extend


class TestBlendAndExtend:
    def test_illustration_matches_the_spec(self) -> None:
        assert illustrative_blended_price([(D(80), D(12)), (D(68), D(12))]) == D(74)

    def test_remaining_and_new_periods_share_the_supplied_price(self) -> None:
        h = history_for()
        st = statuses(h, fixings({1: "78"}), as_of=date(2027, 2, 10),
                      payments=[pay(h, "FIXED", 0, "800000", date(2027, 2, 5))])
        h2 = blend_and_extend(h, st, fixed_leg_id="FIXED", blended_price="74.40",
                              new_termination_date=date(2028, 12, 31), effective_date=date(2027, 2, 1),
                              recorded_at=at(2, 10), amendment_id="BX-1", market_price="68",
                              financing_note="Out-of-the-money 2027 position rolled into 2028",
                              partly_fixed=PartlyFixedRule.complete_on_old_terms())
        record = BlendAndExtend.from_version(h2.latest)
        assert record.old_prices == (D(80),) and record.blended_price == D("74.40")
        assert (record.old_termination_date, record.new_termination_date) == (date(2027, 12, 31), date(2028, 12, 31))
        assert len(record.added_periods) == 24  # 12 new months on each leg
        assert record.financing_note.startswith("Out-of-the-money")
        fixed = h2.instrument.periods("FIXED")
        assert len(fixed) == 24
        prices = [s.amount.price for s in h2.determine(None, as_of=date(2027, 2, 10)) if str(s.leg_id) == "FIXED"]
        assert prices[0] == D(80)  # January was paid: never regenerated
        assert set(prices[2:]) == {D("74.40")}

    def test_extension_needs_volumes_for_scheduled_legs_and_a_later_end(self) -> None:
        h = history_for()
        st = statuses(h, as_of=date(2026, 12, 15))
        with pytest.raises(InvalidSwapAmendmentError, match="ends after"):
            blend_and_extend(h, st, fixed_leg_id="FIXED", blended_price="74", new_termination_date=date(2027, 6, 30),
                             effective_date=date(2027, 1, 1), recorded_at=at(1, 2), amendment_id="BX-1")
        stepped = amend_volume(h, st, quantity="11000", effective_date=date(2027, 7, 1), recorded_at=at(1, 2),
                               amendment_id="VOL-1")
        with pytest.raises(InvalidSwapAmendmentError, match="scheduled volumes"):
            blend_and_extend(stepped, statuses(stepped, as_of=date(2026, 12, 15)), fixed_leg_id="FIXED",
                             blended_price="74", new_termination_date=date(2028, 3, 31),
                             effective_date=date(2027, 1, 1), recorded_at=at(1, 3), amendment_id="BX-1")


# --------------------------------------------------------------------------------------- termination


class TestTermination:
    def test_partial_termination_reduces_remaining_volume_with_a_payment(self) -> None:
        h = history_for()
        st = statuses(h, as_of=date(2026, 12, 15))
        amount = CloseoutAmount(payer="floating_payer", receiver="fixed_payer", amount="125000", currency="USD",
                                payment_date=date(2027, 7, 3), source="agreed")
        out = terminate_partially(h, st, fraction="0.25", effective_date=date(2027, 7, 1), recorded_at=at(6, 28),
                                  amendment_id="PT-1", termination_amount=amount)
        assert out.history.latest.kind is AmendmentKind.PARTIAL_TERMINATION
        q = [p.quantity for p in out.history.instrument.periods("FLOATING")]
        assert q[:6] == [D(10000)] * 6 and q[6:] == [D("7500.00")] * 6
        (cf,) = out.cashflows
        assert (cf.amount.value, cf.payer.party_id, cf.receiver.party_id) == (D(125000), "BANK", "CONSUMER")

    def test_full_termination_cancels_unsettled_periods_and_ends_the_swap(self) -> None:
        h = history_for()
        st = statuses(h, fixings({1: "78", 2: "66", 3: "70"}), as_of=date(2027, 4, 15))
        amount = CloseoutAmount(payer="fixed_payer", receiver="floating_payer", amount="410000", currency="USD",
                                payment_date=date(2027, 4, 20), source="calculation agent")
        out = terminate_fully(h, st, termination_date=date(2027, 4, 15), recorded_at=at(4, 15),
                              amendment_id="FT-1", termination_amount=amount)
        assert {str(s.period_id) for s in out.settlement.owed} >= {"FIXED:000", "FIXED:002"}
        cancelled = {str(a.period_id) for a in out.history.latest.affected}
        assert "FIXED:004" in cancelled and "FIXED:002" not in cancelled
        state = lifecycle_state(out.history, fixings({1: "78", 2: "66", 3: "70"}), as_of=date(2027, 5, 1))
        assert state.contract is ContractState.TERMINATED
        may = next(s for s in state.periods if str(s.period_id) == "FIXED:004")
        assert may.payment_state is PeriodPaymentState.CANCELLED
        assert out.cashflows[0].amount.value == D(410000)
        with pytest.raises(InvalidSwapAmendmentError, match="ended the swap"):
            amend_price(out.history, statuses(h, as_of=date(2027, 4, 15)), leg_id="FIXED", new_price="1",
                        effective_date=date(2027, 6, 1), recorded_at=at(4, 16), amendment_id="X")

    def test_conversion_to_futures_ends_the_swap_with_links(self) -> None:
        h = history_for()
        out = convert_to_futures(h, statuses(h, as_of=date(2026, 12, 15)),
                                 futures=[InstrumentReference(instrument_id="SYN.FUT.2027-03")],
                                 holding_id="HOLD-9", effective_date=date(2027, 1, 1), recorded_at=at(1, 1),
                                 amendment_id="CNV-1")
        v = out.history.latest
        assert v.kind is AmendmentKind.CONVERSION_TO_FUTURES and v.terminates
        assert v.replaced_by == ("futures_holding:HOLD-9", "futures:SYN.FUT.2027-03")
        assert all(a.change is PeriodChange.TRANSFERRED for a in v.affected)


class TestContractState:
    def test_transitions(self) -> None:
        assert check_contract_transition("created", "terminated") is ContractState.TERMINATED
        with pytest.raises(InvalidSwapLifecycleError):
            check_contract_transition("completed", "active")

    def test_created_active_completed(self) -> None:
        h = history_for(termination_date=date(2027, 1, 31))
        assert lifecycle_state(h, as_of=date(2026, 12, 15)).contract is ContractState.CREATED
        inputs = fixings({1: "78"})
        assert lifecycle_state(h, inputs, as_of=date(2027, 1, 15)).contract is ContractState.ACTIVE
        paid = [pay(h, "FIXED", 0, "800000", date(2027, 2, 5)), pay(h, "FLOATING", 0, "780000", date(2027, 2, 5))]
        done = lifecycle_state(h, inputs, as_of=date(2027, 2, 10), payments=paid)
        assert done.contract is ContractState.COMPLETED and not done.outstanding


# ---------------------------------------------------------------------------- novation and clearing


class TestNovationAndClearing:
    def test_novation_replaces_one_party_from_the_effective_date(self) -> None:
        h = history_for()
        st = statuses(h, fixings({1: "78"}), as_of=date(2027, 2, 10),
                      payments=[pay(h, "FIXED", 0, "800000", date(2027, 2, 5))])
        h2, record = novate(h, st, role="floating_payer", incoming=BANK_2, effective_date=date(2027, 3, 1),
                            recorded_at=at(2, 20), novation_id="NOV-1", consent_references=("CONSENT-77",))
        assert (record.outgoing.party_id, record.incoming.party_id, record.remaining.party_id) == \
            ("BANK", "BANK-2", "CONSUMER")
        assert h2.trade.party("floating_payer") == BANK_2
        assert h2.instrument.instrument_id == h.instrument.instrument_id  # identity kept
        assert PeriodKey("FIXED", "FIXED:000") in record.outgoing_periods
        assert PeriodKey("FIXED", "FIXED:005") in record.incoming_periods
        assert h2.latest.details["consent_references"] == "CONSENT-77"

    def test_novation_refuses_a_party_already_on_the_swap(self) -> None:
        h = history_for()
        with pytest.raises(InvalidSwapLifecycleError, match="new to the swap"):
            novate(h, statuses(h, as_of=date(2026, 12, 15)), role="floating_payer", incoming=CONSUMER,
                   effective_date=date(2027, 1, 1), recorded_at=at(1, 1), novation_id="NOV-1")

    def test_clearing_replaces_the_bilateral_swap_with_two_cleared_swaps(self) -> None:
        h = history_for()
        out = clear(h, statuses(h, as_of=date(2026, 12, 15)), clearing_house=CCP, effective_date=date(2026, 12, 20),
                    recorded_at=datetime(2026, 12, 20, tzinfo=UTC), clearing_id="CLR-1")
        a, b = out.cleared
        assert {a.party("fixed_payer").party_id, a.party("floating_payer").party_id} == {"CONSUMER", "CCP"}
        assert {b.party("fixed_payer").party_id, b.party("floating_payer").party_id} == {"BANK", "CCP"}
        assert a.cleared_with == CCP and a.instrument.legs == h.instrument.legs
        v = out.history.latest
        assert v.kind is AmendmentKind.CLEARING and set(v.replaced_by) == {str(a.instrument.instrument_id),
                                                                            str(b.instrument.instrument_id)}


# ------------------------------------------------------------------------------------- compression


class TestCompression:
    def _histories(self):
        first = swap(**{**YEAR, "instrument_id": "SWP-A", "quantity": "10000"})
        second = swap(**{**YEAR, "instrument_id": "SWP-B", "quantity": "4000", "fixed_price": "70"})
        h1 = SwapVersionHistory.start(first, recorded_at=BOOKED, trade=trade_for(first, "T-A"))
        h2 = SwapVersionHistory.start(second, recorded_at=BOOKED, trade=trade_for(second, "T-B", BANK, CONSUMER))
        return h1, h2

    def test_two_swaps_replaced_by_one_with_links_and_cash_differences(self) -> None:
        h1, h2 = self._histories()
        # Net remaining: CONSUMER pays fixed on 6,000 bbl; a replacement at $86.67 would not match cash exactly.
        replacement_swap = swap(**{**YEAR, "instrument_id": "SWP-C", "quantity": "6000", "fixed_price": "86"})
        replacement = trade_for(replacement_swap, "T-C")
        as_of = date(2026, 12, 15)
        out = compress([(h1, statuses(h1, as_of=as_of)), (h2, statuses(h2, as_of=as_of))], [replacement],
                       compression_id="CMP-1", effective_date=date(2027, 1, 1), recorded_at=at(1, 1))
        assert out.equivalent
        assert out.links == {"T-C": ("T-A", "T-B")}
        assert all(h.latest.kind is AmendmentKind.COMPRESSION and h.latest.replaced_by == ("SWP-C",)
                   for h in out.histories)
        # Before: 10,000 x 80 - 4,000 x 70 = 520,000 a month; after: 6,000 x 86 = 516,000.
        consumer = [d for d in out.fixed_amount_differences if d.party_id == "CONSUMER"]
        assert len(consumer) == 12 and consumer[0].before == D(-520000) and consumer[0].after == D(-516000)

    def test_a_replacement_that_changes_floating_volume_is_refused(self) -> None:
        h1, h2 = self._histories()
        wrong = trade_for(swap(**{**YEAR, "instrument_id": "SWP-C", "quantity": "5000"}), "T-C")
        as_of = date(2026, 12, 15)
        with pytest.raises(InvalidSwapLifecycleError, match="floating volume"):
            compress([(h1, statuses(h1, as_of=as_of)), (h2, statuses(h2, as_of=as_of))], [wrong],
                     compression_id="CMP-1", effective_date=date(2027, 1, 1), recorded_at=at(1, 1))


# ----------------------------------------------------------------------------- benchmark transition


NEW = BenchmarkReference(benchmark_id="SYN.NEW", currency="USD", unit="bbl")


def both_benchmarks(old: dict[int, str], new: dict[int, str]):
    inputs = fixings(old)
    other = fixings(new).fixings["SYN.DATED"]
    return replace(inputs, fixings={**inputs.fixings, "SYN.NEW": other})


class TestBenchmarkTransition:
    def test_unfixed_periods_move_and_fixed_ones_keep_their_amounts(self) -> None:
        h = history_for()
        known = fixings({1: "78"})
        st = statuses(h, known, as_of=date(2027, 2, 1))
        h2 = transition_benchmark(h, st, leg_id="FLOATING", old_benchmark_id="SYN.DATED", new_benchmark=NEW,
                                  adjustment_spread="0.50", effective_date=date(2027, 2, 1), recorded_at=at(2, 1),
                                  amendment_id="BT-1", source="fallback provisions, clause 7.2")
        record = BenchmarkTransition.from_version(h2.latest)
        assert record.adjustment_spread == D("0.50") and record.source.startswith("fallback")
        assert PeriodKey("FLOATING", "FLOATING:000") not in record.moved
        inputs = both_benchmarks({1: "78", 2: "60"}, {1: "1", 2: "66"})
        floating = amounts(h2, inputs, as_of=date(2027, 3, 10), leg="FLOATING")
        assert floating[0] == D(780000)  # January fixed on the old benchmark: unchanged
        assert floating[1] == D(665000)  # February on the new benchmark plus 0.50

    def test_partly_fixed_period_needs_a_rule_and_can_split(self) -> None:
        h = history_for()
        st = statuses(h, fixings({1: "78", 2: "66"}, partial={2: 10}), as_of=date(2027, 2, 13))
        with pytest.raises(InvalidSwapAmendmentError, match="part-way through fixing"):
            transition_benchmark(h, st, leg_id="FLOATING", old_benchmark_id="SYN.DATED", new_benchmark=NEW,
                                 effective_date=date(2027, 2, 15), recorded_at=at(2, 13), amendment_id="BT-1",
                                 source="protocol")
        h2 = transition_benchmark(h, st, leg_id="FLOATING", old_benchmark_id="SYN.DATED", new_benchmark=NEW,
                                  effective_date=date(2027, 2, 15), recorded_at=at(2, 13), amendment_id="BT-1",
                                  source="protocol", partly_fixed=PartlyFixedRule.split_at(date(2027, 2, 15)))
        inputs = both_benchmarks({1: "78", 2: "66"}, {2: "70"})
        feb = next(s for s in h2.determine(inputs, as_of=date(2027, 3, 10)) if str(s.period_id) == "FLOATING:001")
        # 10 fixings at 66 on the old benchmark, 10 at 70 on the new: average 68.
        assert feb.amount.price == D(68) and feb.amount.amount == D(680000)
