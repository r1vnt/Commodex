"""End-to-end physical calendar/units contracts, including short and long days."""
from dataclasses import replace
from datetime import date, datetime, time, timezone
from decimal import Decimal

import pint
import pytest

from commodex.core.units import Q_
from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.pricing_periods import resolve_pricing_period
from commodex.core.calendar.types import UTCTimestamp
from commodex.core.calendar.physical import power_delivery as power
from commodex.core.calendar.physical.gas_days import uk_gas_convention, gas_day, delivered_gas_quantity


def inputs():
    known=UTCTimestamp(datetime(2026,12,1,tzinfo=timezone.utc))
    metadata=dict(published_at=known,recorded_at=known,effective_from=date(2026,1,1))
    return metadata,PricingPeriodContext(known,known,strict=False)


@pytest.mark.parametrize(('day','hours','mwh'),[('2027-03-28',23,230),('2027-03-29',24,240),('2027-10-31',25,250)])
def test_ten_megawatts_integrates_actual_delivery_hours(day,hours,mwh):
    metadata,context=inputs();convention=power.gb_settlement_convention(**metadata)
    schedule=power.power_delivery(day,convention,context=context)
    amount=power.delivered_energy(schedule,Q_(Decimal(10),'MW_e'))
    assert schedule.hours==hours and amount.to('MWh_e').magnitude==mwh


def test_january_pricing_to_delivery_to_quantity():
    metadata,context=inputs();convention=power.gb_settlement_convention(**metadata)
    pricing=resolve_pricing_period('JAN27',context=context,profile=convention.profile)
    schedule=power.power_delivery(pricing,convention,context=context)
    assert pricing.purpose.value=='pricing' and schedule.period.purpose.value=='delivery'
    assert len(schedule.intervals)==1488 and schedule.hours==744
    assert power.delivered_energy(schedule,Q_(10,'MW_e')).magnitude==7440


@pytest.mark.parametrize(('day','hours'),[(date(2027,3,27),23),(date(2027,10,30),25)])
def test_fixed_gas_day_quantity_and_constant_flow_have_different_dst_semantics(day,hours):
    metadata,context=inputs();convention=uk_gas_convention(**metadata)
    period=gas_day(day,convention,context=context)
    flow=delivered_gas_quantity(period,rate=Q_(100,'m3/hour'),target_unit='m3')
    fixed=delivered_gas_quantity(period,quantity_per_day=Q_(2400,'m3'),target_unit='m3')
    assert flow.magnitude==100*hours and fixed.magnitude==2400


def test_delivery_holidays_apply_only_when_declared_by_the_product():
    from commodex.core.calendar.business_days import BusinessDayCalendar
    metadata,context=inputs()
    context=replace(context,calendars={'SYNTHETIC.DELIVERY':BusinessDayCalendar(holidays=(date(2027,1,1),))},unknown_publication='include_unpublished')
    convention=power.create_power_convention('SYNTHETIC.WEEKDAY_PEAK',timezone='UTC',**metadata)
    peak=power.load_product('SYNTHETIC.PEAK',kind='peakload',weekdays=(0,1,2,3,4),time_windows=((time(8),time(20)),),eligibility='business',calendar_id='SYNTHETIC.DELIVERY')
    base=power.power_delivery('JAN27',convention,context=context)
    selected=power.power_delivery('JAN27',power.with_load_product(convention,peak),context=context)
    assert base.hours==744 and selected.hours==240
    assert power.delivered_energy(selected,Q_(10,'MW_e')).magnitude==2400


def test_electrical_and_thermal_units_remain_isolated():
    metadata,context=inputs();schedule=power.power_delivery('2027-01-01',power.gb_settlement_convention(**metadata),context=context)
    with pytest.raises(pint.DimensionalityError):power.delivered_energy(schedule,Q_(10,'MW_th'))
    from commodex.core.units.registry import ForeignRegistryError
    foreign=pint.UnitRegistry().Quantity(10,'megawatt')
    with pytest.raises(ForeignRegistryError):power.delivered_energy(schedule,foreign)
