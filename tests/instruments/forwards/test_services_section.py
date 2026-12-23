"""Section 20: forward commitments for commodity-associated services."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from commodex.instruments.forwards import ForwardValidationError
from commodex.instruments.forwards import services as s
from commodex.instruments.forwards.exceptions import MissingForwardInputError
from commodex.instruments.forwards.flexibility.cancellation import (
    CancellationNotice,
    CancellationRight,
)
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.forwards.quantities.fixed import FlowRate
from commodex.instruments.forwards.quantities.scheduled import monthly_schedule


def m3(value) -> QuantityAmount:
    return QuantityAmount(value, "m^3")


def t(value) -> QuantityAmount:
    return QuantityAmount(value, "tonne")


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


BASE = {"provider": "TankCo", "customer": "Trader", "location": "Rotterdam", "commencement": date(2027, 1, 1),
            "completion": date(2028, 1, 1)}
CHARGES = s.ServiceCharges(currency="EUR", reservation_fee=1000, capacity_rate=D("0.5"), unit_charge=2,
                           utilisation_unit="m^3")
RIGHT = CancellationRight(right_id="CXL", holder="Trader", notice=timedelta(days=30),
                          exercisable_from=at(2027, 1, 1), exercisable_until=at(2027, 12, 1))


def storage(**extra):
    terms = dict(BASE, service_id="ST-1", reserved_capacity=m3(100000), charges=CHARGES, facility="Tank Farm 3")
    terms.update(extra)
    return s.StorageCommitment(**terms)


class TestServiceCommitment:
    def test_period_status_and_schedule(self) -> None:
        schedule = monthly_schedule({(2027, 1): 40000, (2027, 2): 50000}, "m^3")
        service = storage(scheduled=schedule, instrument_reference="STORAGE-INSTR-1")
        assert service.dedicated_family == "storage"
        assert service.status_on(date(2026, 12, 31)) is s.ServiceStatus.NOT_COMMENCED
        assert service.status_on(date(2027, 6, 1)) is s.ServiceStatus.ACTIVE
        assert service.status_on(date(2028, 1, 1)) is s.ServiceStatus.COMPLETED
        assert service.scheduled_for(date(2027, 2, 14)) == m3(50000) and service.scheduled_for(date(2027, 5, 1)) is None
        with pytest.raises(ForwardValidationError):
            storage(scheduled=monthly_schedule({(2026, 12): 1}, "m^3"))
        with pytest.raises(ForwardValidationError):
            storage(customer="TankCo")

    def test_statement_reservation_variable_and_minimum(self) -> None:
        service = storage(minimum_utilisation=m3(30000))
        bill = service.statement("2027-03", utilised=m3(20000))
        # Reservation 1,000 + 0.5 x 100,000; utilisation 2 x 20,000; shortfall 2 x 10,000.
        assert (bill.reservation.amount, bill.utilisation.amount, bill.minimum_shortfall.amount) == (51000, 40000, 20000)
        assert bill.total.amount == 111000 and bill.notes
        assert service.statement("2027-04", utilised=m3(35000)).minimum_shortfall.amount == 0
        with pytest.raises(ForwardValidationError):
            storage(minimum_utilisation=m3(1), charges=s.ServiceCharges(currency="EUR", reservation_fee=1))

    def test_availability_abates_charges(self) -> None:
        service = storage(minimum_utilisation=m3(30000),
                          availability=s.AvailabilityTerms(minimum_availability=D(".95"), conditions=("dock open",)))
        bill = service.statement("2027-03", utilised=m3(24000), available_fraction=D(".8"))
        # Minimum scales to 24,000, so no shortfall; 20% of the 51,000 reservation is credited.
        assert bill.minimum_shortfall.amount == 0 and bill.availability_credit.amount == D(10200)
        assert any("below the required" in n for n in bill.notes)

    def test_cancellation(self) -> None:
        service = storage(cancellation=s.CancellationTerms(right=RIGHT, fixed_fee=5000, fee_per_remaining_day=100))
        late = CancellationNotice("N0", "CXL", "Trader", at(2027, 9, 1), at(2027, 9, 10))
        good = CancellationNotice("N1", "CXL", "Trader", at(2027, 9, 1), at(2027, 10, 2))
        outcome = service.cancellation_outcome([late, good], as_of=at(2027, 9, 5))
        assert outcome.notice.notice_id == "N1"
        assert service.status_on(date(2027, 10, 2), cancellation=outcome) is s.ServiceStatus.CANCELLED
        assert service.status_on(date(2027, 10, 1), cancellation=outcome) is s.ServiceStatus.ACTIVE
        # 91 service days cancelled (2 Oct to 1 Jan) at 100 plus the 5,000 fixed fee.
        assert service.cancellation_fee(outcome).amount == 14100
        with pytest.raises(ForwardValidationError):
            storage().cancellation_outcome([good], as_of=at(2027, 9, 5))


class TestFamilies:
    def test_storage_limits(self) -> None:
        service = storage(injection_rate=FlowRate(500, "m^3/hour"), withdrawal_rate=FlowRate(800, "m^3/hour"))
        assert service.inventory_problem(m3(120000)) and service.inventory_problem(m3(90000)) is None
        assert service.rate_problems(injected=FlowRate(10, "m^3/minute"), withdrawn=FlowRate(700, "m^3/hour")) == (
            "injection at 10 m^3/minute exceeds 500 m^3/hour",)
        with pytest.raises(ForwardValidationError):
            storage(reserved_capacity=FlowRate(1, "m^3/hour"))

    def test_capacity(self) -> None:
        rate = FlowRate(1000, "MWh/day")
        firm = s.InfrastructureCapacity(**BASE, service_id="CAP-1", reserved_capacity=rate, charges=CHARGES,
                                        asset="Interconnector", kind="transferable_right", entitlement_reference="R-77")
        assert firm.utilisation_problem(FlowRate(50, "MWh/hour")) and firm.utilisation_problem(FlowRate(40, "MWh/hour")) \
            is None
        with pytest.raises(ForwardValidationError):
            s.InfrastructureCapacity(**BASE, service_id="CAP-2", reserved_capacity=rate, charges=CHARGES,
                                     asset="Interconnector", kind="transferable_right")
        with pytest.raises(ForwardValidationError):
            s.InfrastructureCapacity(**BASE, service_id="CAP-3", reserved_capacity=rate, charges=CHARGES,
                                     asset="Pipe", firmness="interruptible", availability=s.AvailabilityTerms())
        with pytest.raises(ForwardValidationError):
            firm.utilisation_problem(m3(1))

    def test_transportation(self) -> None:
        rail = s.TransportationCommitment(**BASE, service_id="TR-1", reserved_capacity=t(50000), charges=CHARGES,
                                          mode="rail", entry_point="Mine siding", exit_point="Port")
        assert rail.mode is s.TransportMode.RAIL
        terminal = s.TransportationCommitment(**BASE, service_id="TR-2", reserved_capacity=t(1), charges=CHARGES,
                                              mode="terminal", entry_point="Jetty 4")
        assert terminal.exit_point is None
        assert s.TransportationCommitment(**BASE, service_id="TR-3", reserved_capacity=t(1), charges=CHARGES,
                                          mode="road", entry_point="A", exit_point="B").mode is s.TransportMode.TRUCK
        with pytest.raises(ForwardValidationError):
            s.TransportationCommitment(**BASE, service_id="TR-4", reserved_capacity=t(1), charges=CHARGES,
                                       mode="pipeline", entry_point="A")

    def test_processing(self) -> None:
        crush = s.ProcessingCommitment(**BASE, service_id="PR-1", reserved_capacity=t(10000), charges=CHARGES,
                                       process="milling", input_commodity="wheat",
                                       output_specification_reference="FLOUR-T55", loss_allowance=D(".02"))
        assert crush.minimum_output(t(1000)) == t(980)
        assert crush.output_problem(t(1000), t(985)) is None
        assert crush.output_problem(t(1000), t(970)) == "output is 10 tonne below the loss allowance"

    def test_tolling(self) -> None:
        toll = s.TollingCommitment(**BASE, service_id="TL-1", reserved_capacity=t(100000), charges=CHARGES,
                                   inputs=("crude",), yields={"gasoline": D(".45"), "diesel": D(".35")},
                                   guaranteed_yields={"gasoline": D(".42")})
        assert toll.dedicated_family == "tolling" and toll.title_retained_by_customer
        assert toll.expected_outputs(t(1000)) == {"gasoline": t(450), "diesel": t(350)}
        assert toll.yield_shortfalls(t(1000), {"gasoline": t(400), "diesel": t(360)}) == {"gasoline": t(20)}
        with pytest.raises(MissingForwardInputError):
            toll.yield_shortfalls(t(1000), {"diesel": t(1)})
        with pytest.raises(ForwardValidationError):
            s.TollingCommitment(**BASE, service_id="TL-2", reserved_capacity=t(1), charges=CHARGES, inputs=("crude",),
                                yields={"a": D(".7"), "b": D(".5")})


class TestServiceOptions:
    def test_deficiency_rate_and_availability_options(self) -> None:
        charges = s.ServiceCharges(currency="EUR", reservation_fee=1000, capacity_rate=D("0.5"), unit_charge=2,
                                   deficiency_rate=3, utilisation_unit="m^3")
        assert storage(minimum_utilisation=m3(30000), charges=charges).statement(
            "2027-03", utilised=m3(20000)).minimum_shortfall.amount == 30000
        fixed_minimum = storage(minimum_utilisation=m3(30000), availability=s.AvailabilityTerms(scale_minimum=False))
        assert fixed_minimum.statement("2027-03", utilised=m3(24000),
                                       available_fraction=D(".8")).minimum_shortfall.amount == 12000
        tolerant = storage(availability=s.AvailabilityTerms(minimum_availability=D(".95"),
                                                            abate_below_minimum_only=True))
        # Only availability below the 95% guarantee is credited: 51,000 x 15%.
        assert tolerant.statement("2027-03", utilised=m3(0),
                                  available_fraction=D(".8")).availability_credit.amount == 7650

    def test_cancellation_fee_caps(self) -> None:
        good = CancellationNotice("N1", "CXL", "Trader", at(2027, 9, 1), at(2027, 10, 2))

        def fee(**caps):
            service = storage(cancellation=s.CancellationTerms(right=RIGHT, fixed_fee=5000,
                                                               fee_per_remaining_day=100, **caps))
            return service.cancellation_fee(service.cancellation_outcome([good], as_of=at(2027, 9, 5))).amount

        assert (fee(), fee(fee_days_cap=30), fee(fee_cap=10000)) == (14100, 8000, 10000)
        with pytest.raises(ForwardValidationError):
            s.CancellationTerms(right=RIGHT, fee_days_cap=-1)
