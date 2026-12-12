"""Installed-artifact smoke, executable outside the source checkout (research fixtures)."""
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from commodex.core import calendar as cal
from commodex.core.calendar.types import UTCTimestamp, YearMonth, CalendarDefinition, CalendarProvenance, HolidayRule, WeekMask
from commodex.core.calendar.contract_cycles import ContractListing
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.versioning import CalendarVersionHistory
from commodex.core.units import Q_

def utc(year, month, day, hour=0):
    return UTCTimestamp(datetime(year, month, day, hour, tzinfo=timezone.utc))

def _brent_research_lifecycle(month,as_of=None):
    from commodex.core.calendar import contract_dates as lifecycle
    from commodex.core.calendar.expiry_rules import ExpiryRuleRegistry,build_product_rule_template,product_rule_context
    known=utc(2026,12,11)
    template=build_product_rule_template('ice_brent',product_id='ICE.BRENT.RESEARCH',calendar_id='EXAMPLE.BASIS',published_at=known,recorded_at=known)
    ltd=next(r for r in template.rules if r.event_type.value=='LTD')
    rules=(ltd,)+tuple(lifecycle.ContractDateRule(f'ICE.BRENT.{kind}','ICE.BRENT.RESEARCH',kind,
        anchor=lifecycle.ContractAnchor('contract_event',event=lifecycle.EventReference('LTD')),published_at=known,recorded_at=known) for kind in ('FND','LND'))
    definition=replace(template.definition,rule_ids=tuple(r.rule_id for r in rules))
    basis=CalendarDefinition('EXAMPLE.BASIS','Explicit test calendar basis','business','Europe/London',WeekMask.MON_FRI,
        (HolidayRule('Christmas',month=12,day=25),HolidayRule('New Year',month=1,day=1)),(),(),date(2026,1,1),None,'fixture',
        CalendarProvenance('Explicit research calendar basis',published_at=known,status='confirmed'))
    contract=lifecycle.ContractReference('ICE.BRENT.'+month.isoformat(),'ICE.BRENT.RESEARCH',YearMonth(month.year,month.month))
    registry=ExpiryRuleRegistry();registry.register_many(rules=rules,definitions=(definition,),contracts=(contract,))
    ctx=lifecycle.LifecycleContext(calendars={'EXAMPLE.BASIS':basis},rule_context=product_rule_context())
    return lifecycle.get_contract_lifecycle(contract,registry=registry,context=ctx,as_of=known if as_of is None else as_of,strict=False)


def run():
    known = utc(2026, 12, 11)
    cutoff = utc(2027, 1, 15)
    chain = tuple(ContractListing(f'ICE.{month}', 'ICE.BRENT.RESEARCH', 'ICE', YearMonth(2027, month),
        known, known, None, 'listed', 'EXPLICIT.RESEARCH', '1', known, False, ()) for month in (3, 4, 5))
    profile = cal.PricingPeriodProfile('EXAMPLE.INSTALLED', 'UTC', published_at=known,
        recorded_at=known, monthly_resolution='listed')
    context = cal.PricingPeriodContext(reference_timestamp=cutoff, as_of=cutoff,
        period_profile=profile, contract_chain=chain, strict=False)
    prompt = cal.resolve_pricing_period('M1', context=context)
    assert prompt.tenor == YearMonth(2027, 3)
    lifecycle = _brent_research_lifecycle(date(2027, 3, 1), as_of=cutoff)
    assert cal.get_last_trade_date(lifecycle) == date(2027, 1, 29)
    for convention in ('UK_POWER', 'UK_GAS'):
        period = cal.parse_period('Q1-2027', convention=convention,
            reference_timestamp=known, as_of=known)
        delivery = cal.delivery_schedule(period, product='BASELOAD')
        assert delivery.delivery_hours == 2159
        if convention == 'UK_POWER':
            assert (Q_(Decimal(10), 'MW_e') * Q_(delivery.delivery_hours, 'hour')).to('MWh_e').magnitude == 21590
    payment_cutoff = utc(2027, 2, 2)
    bank = CalendarDefinition('BANK.INSTALLED', 'Synthetic bank fixture', 'business', 'UTC',
        WeekMask.MON_FRI, (), (), (), date(2026, 1, 1), None, '1',
        CalendarProvenance('Installed smoke synthetic fixture', published_at=known, status='confirmed'))
    fixings = cal.generate_monthly_fixing_schedule(YearMonth(2027, 1), benchmark_id='TEST.INSTALLED',
        calendar=BusinessDayCalendar(), as_of=payment_cutoff)
    spec = cal.SettlementRuleSpec('TEST.INSTALLED.PAY', anchor_kind='final_fixing',
        payment_calendar_id='BANK.INSTALLED', lag_rule=cal.SettlementLagRule(offset=2))
    history = CalendarVersionHistory(bank.calendar_id).append_version(bank, recorded_at=known)
    payment = cal.resolve_payment_date(fixings, spec=spec, payment_calendar=history,
        as_of=payment_cutoff, recorded_as_of=payment_cutoff)
    restored = loads(dumps(payment))
    assert restored == payment
    assert restored.due_date == date(2027, 2, 2)
    assert restored.as_of == restored.recorded_as_of == payment_cutoff
    assert restored.provenance
    provider_registry = cal.CalendarRegistry()
    provider_registry.register_provider(cal.InMemoryCalendarProvider((bank,)))
    custom = provider_registry.resolve(bank.calendar_id, start=date(2027, 1, 4), end=date(2027, 1, 8), as_of=payment_cutoff)
    assert custom.is_business_day(date(2027, 1, 4))

if __name__ == '__main__':
    run()
