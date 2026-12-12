# Executable research workflows

Install from the repository with `python -m pip install .`. Development checks use `python -m pip install ".[dev]"`. Python 3.11 through 3.14 is declared supported. Windows installs include `tzdata`; optional external backend packages use `.[calendars]`.

Run the Python blocks below in order in one session. All conventions and dates here are synthetic research inputs. The lifecycle date is supplied example data, not independent exchange evidence.

```python
from datetime import date, datetime, timezone
from decimal import Decimal
from commodex.core import calendar as cal
from commodex.core.calendar import contract_dates as lifecycle
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.contract_cycles import ContractListing
from commodex.core.calendar.expiry_rules import ExpiryRuleRegistry
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.types import (
    UTCTimestamp, YearMonth, CalendarDefinition, CalendarProvenance, WeekMask,
)
from commodex.core.calendar.versioning import CalendarVersionHistory
from commodex.core.units import Q_

def utc(year, month, day):
    return UTCTimestamp(datetime(year, month, day, tzinfo=timezone.utc))

known = utc(2026, 12, 11)
cutoff = utc(2027, 1, 15)
```

## Relative contract to lifecycle

A listed prompt requires the eligible contract chain. `reference_timestamp` anchors `M1`; `as_of` constrains information. These inputs can move independently.

```python
chain = tuple(
    ContractListing(f'RESEARCH.{month}', 'RESEARCH.PRODUCT', 'EXAMPLE',
        YearMonth(2027, month), known, known, None, 'listed',
        'EXPLICIT.RESEARCH', '1', known, False, ())
    for month in (3, 4, 5)
)
profile = cal.PricingPeriodProfile('RESEARCH.LISTED', 'UTC',
    published_at=known, recorded_at=known, monthly_resolution='listed')
context = cal.PricingPeriodContext(reference_timestamp=cutoff, as_of=cutoff,
    period_profile=profile, contract_chain=chain, strict=False)
prompt = cal.resolve_pricing_period('M1', context=context)
assert prompt.tenor == YearMonth(2027, 3)

contract = lifecycle.ContractReference('RESEARCH.3', 'RESEARCH.PRODUCT', prompt.tenor)
rule = lifecycle.ContractDateRule('RESEARCH.LTD', 'RESEARCH.PRODUCT', 'LTD',
    anchor=lifecycle.ContractAnchor('explicit_date', value=date(2027, 1, 29)),
    published_at=known, recorded_at=known, verification_status='synthetic')
definition = lifecycle.LifecycleDefinition('RESEARCH.PRODUCT', (rule.rule_id,),
    published_at=known, recorded_at=known)
rules = ExpiryRuleRegistry()
rules.register_many(rules=(rule,), definitions=(definition,), contracts=(contract,))
events = lifecycle.get_contract_lifecycle(contract, registry=rules, as_of=cutoff, strict=False)
assert lifecycle.get_last_trade_date(events) == date(2027, 1, 29)
```

Use verified, effective product definitions and calendars for production. `strict=False` is deliberate for this synthetic example. A more detailed research rule template appears in the [installed workflow smoke](../../tests/calendar_installed_smoke.py).

## Power delivery to MWh

```python
power_period = cal.parse_period('Q1-2027', convention='UK_POWER',
    reference_timestamp=known, as_of=known)
power = cal.delivery_schedule(power_period, product='BASELOAD')
assert power.delivery_hours == 2159
energy = (Q_(Decimal(10), 'MW_e') * Q_(power.delivery_hours, 'hour')).to('MWh_e')
assert energy.magnitude == 21590
```

This research convention follows London local dates. The spring clock change reduces elapsed hours. Peak products require a declared profile and holiday basis; unknown product names raise.

## Gas delivery intervals

```python
gas_period = cal.parse_period('Q1-2027', convention='UK_GAS',
    reference_timestamp=known, as_of=known)
gas = cal.delivery_schedule(gas_period, product='BASELOAD')
assert gas.delivery_hours == 2159
```

`UK_GAS` is a synthetic 05:00 London gas-day convention. Use actual elapsed intervals for hourly flow quantities. Daily quantities require the contract's gas-day denominator.

## Monthly fixings to payment and persistence

```python
payment_cutoff = utc(2027, 2, 2)
bank = CalendarDefinition('RESEARCH.BANK', 'Synthetic bank fixture', 'business', 'UTC',
    WeekMask.MON_FRI, (), (), (), date(2026, 1, 1), None, '1',
    CalendarProvenance('Synthetic bank fixture', published_at=known, status='confirmed'))
history = CalendarVersionHistory(bank.calendar_id).append_version(bank, recorded_at=known)
fixings = cal.generate_monthly_fixing_schedule(YearMonth(2027, 1),
    benchmark_id='RESEARCH.ASSESSMENT', calendar=BusinessDayCalendar(), as_of=payment_cutoff)
spec = cal.SettlementRuleSpec('RESEARCH.PAY', anchor_kind='final_fixing',
    payment_calendar_id=bank.calendar_id, lag_rule=cal.SettlementLagRule(offset=2))
payment = cal.resolve_payment_date(fixings, spec=spec, payment_calendar=history,
    as_of=payment_cutoff, recorded_as_of=payment_cutoff)
assert payment.due_date == date(2027, 2, 2)
restored = loads(dumps(payment))
assert restored == payment
assert restored.as_of == restored.recorded_as_of == payment_cutoff
assert restored.provenance
```

The named rule supplies the final scheduled-fixing anchor and two payment business days. This example does not require or invent prices. An actual-publication anchor needs a fixing result or summary containing eligible publication timestamps.
