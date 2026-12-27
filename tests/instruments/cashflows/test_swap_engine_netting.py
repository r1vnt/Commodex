"""Regression: the swap cash flow engine must never report a partial netting group as payable (swaps spec 1.2).

Fixed-floating swap, 10,000 bbl a month, fixed price $70.00, floating average unknown.

    Engine output            Old (bug)                       Correct
    leg_cashflows            fixed 700,000 resolved,         unchanged: gross legs kept for audit
                             floating unresolved
    net_cashflows            fixed 700,000 as a resolved     nothing: the group waits for the
                             payment                         floating leg
    pending netting groups   n/a                             one group, known gross 700,000,
                                                             missing leg FLOATING

The other five findings of 1.2 are covered below: net identities carry the party pair and payment
date, netting spans periods, each leg has its own periods, quantity comes from the leg period, and
a correction names the period it corrects.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from commodex.instruments.cashflows.derivatives import (
    SwapCashFlowSpec,
    SwapCategory,
    SwapLegSpec,
    SwapPeriodSpec,
    correct_swap_period,
    generate_swap_cashflows,
)
from commodex.instruments.cashflows.references import PartyReference

FIXED_PAYER = PartyReference(party_id="CONSUMER", role="fixed_payer")
FLOAT_PAYER = PartyReference(party_id="BANK", role="floating_payer")
OTHER_BANK = PartyReference(party_id="BANK-2", role="floating_payer")


def legs(*, quantity=D(10000), fixed_periods=None, floating_periods=None, floating_payer=FLOAT_PAYER):
    return (
        SwapLegSpec(leg_id="FIXED", payer=FIXED_PAYER, receiver=floating_payer, currency="USD",
                    fixed_price=D(70), quantity=quantity, periods=fixed_periods),
        SwapLegSpec(leg_id="FLOATING", payer=floating_payer, receiver=FIXED_PAYER, currency="USD",
                    floating_reference_key="WTI_AVG", quantity=quantity, periods=floating_periods),
    )


def month(pid, pay, **observations):
    return SwapPeriodSpec(period_id=pid, payment_date=pay, observations=observations)


def spec(swap_legs, periods=(), **extra):
    return SwapCashFlowSpec(cashflow_id_prefix="SWP", instrument_id="SWP-1",
                            category=SwapCategory.FIXED_FOR_FLOATING, legs=swap_legs, periods=periods, **extra)


# Finding 1: the regression that matters most.
def test_missing_floating_fixing_holds_the_whole_netting_group_back() -> None:
    result = generate_swap_cashflows(spec(legs(), (month("JAN", date(2027, 2, 5)),)), perspective_party=FIXED_PAYER)

    fixed, floating = result.leg_cashflows
    assert fixed.is_resolved and fixed.amount.value == D(700000)
    assert not floating.is_resolved

    assert result.net_cashflows == ()  # the old engine put the 700,000 fixed payment here
    (group,) = result.pending_netting_groups
    assert group.missing_leg_cashflow_ids == ("SWP-JAN-FLOATING",)
    assert group.known_gross == {"SWP-JAN-FIXED": D(-700000)}
    assert not group.payable


def test_group_is_released_once_every_leg_is_resolved() -> None:
    result = generate_swap_cashflows(spec(legs(), (month("JAN", date(2027, 2, 5), WTI_AVG=D(78)),)),
                                     perspective_party=FIXED_PAYER)
    (net,) = result.net_cashflows
    assert net.signed_amount == D(80000)
    assert result.pending_netting_groups == ()


def test_a_lone_unresolved_leg_is_not_reported_as_a_settlement() -> None:
    lone = (SwapLegSpec(leg_id="FLOATING", payer=FLOAT_PAYER, receiver=FIXED_PAYER, currency="USD",
                        floating_reference_key="WTI_AVG", quantity=D(10000)),)
    result = generate_swap_cashflows(spec(lone, (month("JAN", date(2027, 2, 5)),)))
    assert result.net_cashflows == ()
    assert len(result.pending_netting_groups) == 1


# Finding 2: net identities.
def test_net_identity_includes_party_pair_and_payment_date() -> None:
    first = legs()
    second = tuple(
        SwapLegSpec(leg_id=f"{leg.leg_id}-2", payer=OTHER_BANK if leg.payer == FLOAT_PAYER else leg.payer,
                    receiver=OTHER_BANK if leg.receiver == FLOAT_PAYER else leg.receiver, currency="USD",
                    fixed_price=leg.fixed_price, floating_reference_key=leg.floating_reference_key,
                    quantity=leg.quantity)
        for leg in first
    )
    result = generate_swap_cashflows(spec(first + second, (month("JAN", date(2027, 2, 5), WTI_AVG=D(78)),)),
                                     perspective_party=FIXED_PAYER)
    ids = sorted(str(cf.cashflow_id) for cf in result.net_cashflows)
    assert len(ids) == 2 and len(set(ids)) == 2
    assert all("2027-02-05" in i for i in ids)
    assert any("BANK-2" in i for i in ids)


# Findings 3 and 4: each leg has its own periods, and netting spans them on a shared payment date.
def test_monthly_floating_and_quarterly_fixed_net_on_the_shared_payment_date() -> None:
    pay = date(2027, 4, 5)
    quarterly = (SwapPeriodSpec(period_id="Q1", accrual_start=date(2027, 1, 1), accrual_end=date(2027, 3, 31),
                                payment_date=pay, quantity=D(30000)),)
    monthly = tuple(
        SwapPeriodSpec(period_id=m, payment_date=pay, quantity=D(10000), observations={"WTI_AVG": D(p)})
        for m, p in (("JAN", "78"), ("FEB", "66"), ("MAR", "71"))
    )
    result = generate_swap_cashflows(spec(legs(quantity=None, fixed_periods=quarterly, floating_periods=monthly)),
                                     perspective_party=FIXED_PAYER)

    assert [str(cf.cashflow_id) for cf in result.leg_cashflows] == [
        "SWP-Q1-FIXED", "SWP-JAN-FLOATING", "SWP-FEB-FLOATING", "SWP-MAR-FLOATING"]
    (net,) = result.net_cashflows
    assert net.signed_amount == D(50000)  # 2,150,000 floating - 2,100,000 fixed
    assert net.payment_date == pay
    assert len(net.components) == 4
    assert net.metadata.attributes["period_ids"] == ("Q1", "JAN", "FEB", "MAR")


def test_netting_agreement_separates_groups() -> None:
    pay = date(2027, 2, 5)
    with_agreement = spec(legs(), (month("JAN", pay, WTI_AVG=D(78)),), netting_agreement_id="ISDA-2002")
    (net,) = generate_swap_cashflows(with_agreement).net_cashflows
    assert "ISDA-2002" in str(net.cashflow_id)
    assert net.metadata.attributes["netting_agreement_id"] == "ISDA-2002"


def test_legs_without_their_own_periods_still_use_the_shared_ones() -> None:
    result = generate_swap_cashflows(spec(legs(), (month("JAN", date(2027, 2, 5), WTI_AVG=D(78)),
                                                   month("FEB", date(2027, 3, 5), WTI_AVG=D(66)))),
                                     perspective_party=FIXED_PAYER)
    assert [cf.signed_amount for cf in result.net_cashflows] == [D(80000), D(-40000)]


# Finding 5: quantity comes from the leg period.
def test_step_up_volume_comes_from_each_period() -> None:
    periods = tuple(
        SwapPeriodSpec(period_id=m, payment_date=date(2027, n + 1, 5), quantity=D(q), observations={"WTI_AVG": D(70)})
        for n, (m, q) in enumerate((("JAN", 10000), ("FEB", 12000), ("MAR", 15000)), start=1)
    )
    result = generate_swap_cashflows(spec(legs(quantity=None), periods), net_matching_legs=False,
                                     perspective_party=FIXED_PAYER)
    fixed = [cf.amount.value for cf in result.leg_cashflows if cf.leg_id == "FIXED"]
    assert fixed == [D(700000), D(840000), D(1050000)]


def test_leg_quantities_override_a_shared_period_per_leg() -> None:
    period = SwapPeriodSpec(period_id="JAN", payment_date=date(2027, 2, 5), observations={"WTI_AVG": D(70)},
                            leg_quantities={"FIXED": D(5000)})
    result = generate_swap_cashflows(spec(legs(), (period,)), net_matching_legs=False)
    by_leg = {cf.leg_id: cf.amount.value for cf in result.leg_cashflows}
    assert by_leg == {"FIXED": D(350000), "FLOATING": D(700000)}


def test_a_leg_with_no_quantity_anywhere_is_refused() -> None:
    with pytest.raises(ValueError, match="FIXED.*JAN"):
        generate_swap_cashflows(spec(legs(quantity=None), (month("JAN", date(2027, 2, 5), WTI_AVG=D(70)),)))


def test_period_ids_must_be_unique_within_a_leg() -> None:
    dup = (month("JAN", date(2027, 2, 5)), month("JAN", date(2027, 2, 5)))
    with pytest.raises(ValueError, match="Duplicate period_id"):
        spec(legs(fixed_periods=dup, floating_periods=dup))


# Finding 6: corrections name the period they correct.
def paid_january():
    s = spec(legs(), (month("JAN", date(2027, 2, 5), WTI_AVG=D(78)),))
    return s, generate_swap_cashflows(s, perspective_party=FIXED_PAYER)


def test_revised_benchmark_adjusts_the_named_period_only() -> None:
    s, result = paid_january()
    # One day of a 20-day average revised by $1.00 moves the average by $0.05: 10,000 x 0.05 = $500.
    correction = correct_swap_period(s, result, period_id="JAN", leg_id="FLOATING",
                                     revised_observations={"WTI_AVG": D("78.05")},
                                     prior_settled_amount=D(780000), payment_date=date(2027, 3, 5),
                                     perspective_party=FIXED_PAYER)
    adj = correction.adjustment
    assert adj.signed_amount == D(500)
    assert adj.payment_date == date(2027, 3, 5)
    assert adj.metadata.attributes["corrects_period_id"] == "JAN"
    assert adj.metadata.attributes["prior_cashflow_id"] == "SWP-JAN-FLOATING"
    assert correction.original is result.leg_cashflows[1]
    assert correction.revised.amount.value == D(780500)


def test_correction_refuses_an_unknown_period_or_leg() -> None:
    s, result = paid_january()
    with pytest.raises(ValueError, match="unknown period"):
        correct_swap_period(s, result, period_id="FEB", leg_id="FLOATING", revised_observations={"WTI_AVG": D(1)},
                            payment_date=date(2027, 3, 5))
    with pytest.raises(ValueError, match="unknown leg"):
        correct_swap_period(s, result, period_id="JAN", leg_id="NOPE", revised_observations={"WTI_AVG": D(1)},
                            payment_date=date(2027, 3, 5))


def test_correction_refuses_a_stale_prior_amount_and_an_unpaid_period() -> None:
    s, result = paid_january()
    with pytest.raises(ValueError, match="prior settled amount"):
        correct_swap_period(s, result, period_id="JAN", leg_id="FLOATING",
                            revised_observations={"WTI_AVG": D("78.05")}, prior_settled_amount=D(770000),
                            payment_date=date(2027, 3, 5))
    pending = spec(legs(), (month("JAN", date(2027, 2, 5)),))
    with pytest.raises(ValueError, match="not resolved"):
        correct_swap_period(pending, generate_swap_cashflows(pending), period_id="JAN", leg_id="FLOATING",
                            revised_observations={"WTI_AVG": D(78)}, payment_date=date(2027, 3, 5))


def test_unchanged_revision_produces_a_zero_adjustment() -> None:
    s, result = paid_january()
    correction = correct_swap_period(s, result, period_id="JAN", leg_id="FLOATING",
                                     revised_observations={"WTI_AVG": D(78)}, payment_date=date(2027, 3, 5))
    assert correction.adjustment.amount.value == D(0)
