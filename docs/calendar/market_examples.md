# Worked market examples

This guide gives self-contained, executable Python workflows for the ten markets requested in the Calendar roadmap. All sessions, holiday rules, gas-day clocks, regulatory dates and benchmark clocks below use **explicitly synthetic** research inputs unless explicitly noted as selected source-checked dates for ICE Brent.

| Market | Verification note | Covered operations |
| --- | --- | --- |
| 1. ICE Brent | Selected LTD/FND/LND dates match bundled source-checked fixture; full venue calendar synthetic | Contract lifecycle (`LTD`/`FND`/`LND`) |
| 2. NYMEX WTI | Synthetic convenience convention (`nymex_wti` template) | Monthly lifecycle dates |
| 3. Henry Hub natural gas | Synthetic `America/Chicago` 09:00 gas day (`US_GAS`) | Gas-day boundaries and constant-flow quantity |
| 4. Dutch TTF natural gas | Synthetic `Europe/Amsterdam` 06:00 gas day (`EUROPEAN_GAS`) + payment | Gas delivery boundaries and swap settlement |
| 5. European electricity | Synthetic `EUROPEAN_POWER` / `UK_POWER` DST intervals | 23h/25h DST delivery to MWh via `core/units` |
| 6. LME copper | Synthetic LME prompt-curve configuration | Cash, TOM, 3M rolling prompts, weekly/monthly curve, exclude override |
| 7. Agricultural futures | Synthetic CBOT corn/soybean cycle specifications | Eligible vs listed H/K/N/U/Z separation |
| 8. Carbon allowances | Synthetic EU ETS / UK ETS scoped operations | Compliance scheme + vintage isolation |
| 9. Freight derivatives | Synthetic Baltic-style weekly assessment + bank calendar | Assessment fixings to historical settlement replay |
| 10. Benchmark-linked physical contract | Synthetic physical delivery + Platts-style fixing + settlement | Physical delivery schedule, partial average, payment replay |

Run each section in order in one Python session, or run the standalone verification test suite (`tests/core/calendar/test_docs_examples.py`).

## Shared setup (synthetic helpers)

```python
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from dataclasses import replace

from commodex.core import calendar as cal
from commodex.core.calendar import contract_dates as lifecycle
from commodex.core.calendar import fixing_schedules as fixing
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.contract_cycles import (
    LMEPromptConfig,
    ListingStatus,
    PromptOverrideNotice,
    generate_lme_prompts,
    get_contract_cycle,
    resolve_cash_prompt,
    resolve_three_month_prompt,
    resolve_tom_prompt,
    validate_contract_listing,
)
from commodex.core.calendar.exceptions import UnsupportedContractMonthError
from commodex.core.calendar.environmental_markets import carbon_allowances
from commodex.core.calendar.expiry_rules import (
    ExpiryRuleRegistry,
    build_product_rule_template,
    product_rule_context,
)
from commodex.core.calendar.physical import gas_day, resolve_power_delivery, uk_gas_convention, gb_settlement_convention
from commodex.core.calendar.physical.gas_days import delivered_gas_quantity
from commodex.core.calendar.physical_markets import base as physical_base, energy as physical_energy
from commodex.core.calendar.reference import ReferenceLedger, ReferenceRecord, ReferenceSource
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.settlement_calendars import SettlementLagRule, resolve_payment_date
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    HolidayRule,
    UTCTimestamp,
    WeekMask,
    YearMonth,
)
from commodex.core.calendar.versioning import CalendarVersionHistory
from commodex.core.units import Q_


def utc(year, month, day, hour=0):
    return UTCTimestamp(datetime(year, month, day, hour, tzinfo=UTC))


known = utc(2026, 12, 1)
cutoff = utc(2027, 1, 15)
synthetic_ctx = cal.PricingPeriodContext(
    reference_timestamp=cutoff,
    as_of=cutoff,
    period_profile=cal.PricingPeriodProfile(
        "EXAMPLE.SYNTHETIC",
        "UTC",
        published_at=known,
        recorded_at=known,
        monthly_resolution="calendar",
    ),
    strict=False,
)
```

## 1. ICE Brent crude futures (source-checked lifecycle dates, synthetic holiday basis)

```python
brent_template = build_product_rule_template(
    "ice_brent",
    product_id="ICE.BRENT.SYNTHETIC",
    calendar_id="EXAMPLE.LONDON",
    published_at=known,
    recorded_at=known,
)
brent_ltd = next(r for r in brent_template.rules if r.event_type.value == "LTD")
brent_rules = (brent_ltd,) + tuple(
    lifecycle.ContractDateRule(
        f"ICE.BRENT.{kind}",
        "ICE.BRENT.SYNTHETIC",
        kind,
        anchor=lifecycle.ContractAnchor("contract_event", event=lifecycle.EventReference("LTD")),
        published_at=known,
        recorded_at=known,
    )
    for kind in ("FND", "LND")
)
brent_def = replace(brent_template.definition, rule_ids=tuple(r.rule_id for r in brent_rules))
london_basis = CalendarDefinition(
    "EXAMPLE.LONDON",
    "Synthetic London basis",
    "business",
    "Europe/London",
    WeekMask.MON_FRI,
    (HolidayRule("Christmas", month=12, day=25), HolidayRule("New Year", month=1, day=1)),
    (),
    (),
    date(2026, 1, 1),
    None,
    "fixture",
    CalendarProvenance("Synthetic calendar basis", published_at=known, status="confirmed"),
)
brent_h27 = lifecycle.ContractReference("ICE.BRENT.H27", "ICE.BRENT.SYNTHETIC", YearMonth(2027, 3))
brent_reg = ExpiryRuleRegistry()
brent_reg.register_many(rules=brent_rules, definitions=(brent_def,), contracts=(brent_h27,))
brent_lifecycle = lifecycle.get_contract_lifecycle(
    brent_h27,
    registry=brent_reg,
    context=lifecycle.LifecycleContext(calendars={"EXAMPLE.LONDON": london_basis}, rule_context=product_rule_context()),
    as_of=cutoff,
    strict=False,
)
assert lifecycle.get_last_trade_date(brent_lifecycle) == date(2027, 1, 29)
```

## 2. NYMEX WTI crude futures (synthetic lifecycle template)

```python
wti_template = build_product_rule_template(
    "nymex_wti",
    product_id="NYMEX.WTI.SYNTHETIC",
    calendar_id="EXAMPLE.NY",
    published_at=known,
    recorded_at=known,
)
ny_basis = CalendarDefinition(
    "EXAMPLE.NY",
    "Synthetic New York basis",
    "business",
    "America/New_York",
    WeekMask.MON_FRI,
    (HolidayRule("Christmas", month=12, day=25), HolidayRule("New Year", month=1, day=1)),
    (),
    (),
    date(2026, 1, 1),
    None,
    "fixture",
    CalendarProvenance("Synthetic calendar basis", published_at=known, status="confirmed"),
)
wti_j27 = lifecycle.ContractReference("NYMEX.WTI.J27", "NYMEX.WTI.SYNTHETIC", YearMonth(2027, 4))
wti_reg = ExpiryRuleRegistry()
wti_reg.register_many(
    rules=wti_template.rules,
    definitions=(wti_template.definition,),
    contracts=(wti_j27,),
)
wti_lifecycle = lifecycle.get_contract_lifecycle(
    wti_j27,
    registry=wti_reg,
    context=lifecycle.LifecycleContext(calendars={"EXAMPLE.NY": ny_basis}, rule_context=product_rule_context()),
    as_of=cutoff,
    strict=False,
)
assert lifecycle.get_last_trade_date(wti_lifecycle) == date(2027, 3, 22)
```

## 3. Henry Hub natural gas (synthetic US gas day and flow quantity)

```python
hh_period = cal.parse_period("JAN27", convention="US_GAS", reference_timestamp=known, as_of=known)
hh_schedule = cal.delivery_schedule(hh_period, product="BASELOAD")
assert hh_period.start == UTCTimestamp.from_iso("2027-01-01T15:00:00Z")
assert hh_schedule.delivery_hours == 744
hh_total = (Q_(Decimal(1000), "MMBtu/hour") * Q_(hh_schedule.delivery_hours, "hour")).to("MMBtu")
assert hh_total.magnitude == 744000
```

## 4. Dutch TTF natural gas (synthetic 06:00 Amsterdam gas day and swap payment)

```python
ttf_period = cal.parse_period("FEB27", convention="EUROPEAN_GAS", reference_timestamp=known, as_of=known)
ttf_schedule = cal.delivery_schedule(ttf_period, product="BASELOAD")
assert ttf_period.start == UTCTimestamp.from_iso("2027-02-01T05:00:00Z")
assert ttf_schedule.delivery_hours == 672
ttf_fixings = fixing.generate_monthly_fixing_schedule(
    YearMonth(2027, 2),
    price_reference="ARGUS.TTF_DA",
    frequency="pricing",
    as_of=utc(2027, 3, 1),
)
assert len(ttf_fixings.fixings) == 20
```

## 5. European electricity (synthetic DST delivery to MWh)

```python
uk_power_short_day = cal.parse_period("2027-03-28", convention="UK_POWER", reference_timestamp=known, as_of=known)
short_sched = cal.delivery_schedule(uk_power_short_day, product="BASELOAD")
assert short_sched.delivery_hours == 23
assert (Q_(Decimal(100), "MW_e") * Q_(short_sched.delivery_hours, "hour")).to("MWh_e").magnitude == 2300

de_power_long_day = cal.parse_period("2027-10-31", convention="EUROPEAN_POWER", reference_timestamp=known, as_of=known)
long_sched = cal.delivery_schedule(de_power_long_day, product="BASELOAD")
assert long_sched.delivery_hours == 25
assert (Q_(Decimal(100), "MW_e") * Q_(long_sched.delivery_hours, "hour")).to("MWh_e").magnitude == 2500
```

## 6. LME copper prompts (cash, TOM, 3M rolling prompt and exclude override)

```python
lme_ref = date(2027, 3, 16)
copper = get_contract_cycle("LME.COPPER.CA")
assert resolve_tom_prompt(lme_ref, cycle=copper).prompt_date == date(2027, 3, 17)
assert resolve_cash_prompt(lme_ref, cycle=copper).prompt_date == date(2027, 3, 18)
assert resolve_three_month_prompt(lme_ref, cycle=copper).prompt_date == date(2027, 6, 16)
curve = generate_lme_prompts(lme_ref, cycle=copper)
assert len(curve) > 60
excluded_cfg = LMEPromptConfig(
    product_id="CA",
    max_horizon_months=12,
    overrides=(PromptOverrideNotice(prompt_date=date(2027, 6, 16), action="exclude"),),
)
assert resolve_three_month_prompt(lme_ref, config=excluded_cfg).prompt_date != date(2027, 6, 16)
```

## 7. Agricultural futures (eligible cycle vs listed chain)

```python
corn = get_contract_cycle("CBOT.CORN.ZC")
assert corn.eligible_months == frozenset({3, 5, 7, 9, 12})
try:
    validate_contract_listing(corn, YearMonth(2027, 1), reference_date=date(2026, 6, 1))
    raise AssertionError("January must not be eligible under CBOT Corn")
except UnsupportedContractMonthError:
    pass
assert validate_contract_listing(corn, YearMonth(2027, 3), reference_date=date(2026, 6, 1), require_listed=True) == ListingStatus.ACTIVE
```

## 8. Carbon allowances (scheme- and vintage-isolated compliance operations)

```python
ets_record = ReferenceRecord(
    record_id="EUA.2027.SYNTH",
    entity_id=carbon_allowances.rule_id("EXAMPLE.EUA", scheme_id="EU_ETS", vintage=2027),
    category="operational_market",
    version="1",
    version_basis="calendar_date",
    valid_from=date(2027, 1, 1),
    valid_to=date(2028, 1, 1),
    published_at=known,
    recorded_at=known,
    source=ReferenceSource("SYNTHETIC.ETS", "Example only", "Synthetic compliance schedule"),
    payload={
        "family": carbon_allowances.FAMILY_ID,
        "domain": carbon_allowances.DOMAIN,
        "market_id": "EXAMPLE.EUA",
        "commodity_id": "EUA",
        "location_id": "EU",
        "timezone": "Europe/Brussels",
        "scheme_id": "EU_ETS",
        "vintage": 2027,
        "operations": {
            "surrender": {
                "kind": "window",
                "weekdays": [0, 1, 2, 3, 4],
                "start_local": "08:00",
                "end_local": "17:00",
            }
        },
    },
    confirmation_status="confirmed",
    verification_status="unverified",
)
ets_registry = physical_base.PhysicalMarketRegistry(ReferenceLedger((ets_record,)))
ets_cal = carbon_allowances.get_calendar(
    ets_registry,
    "EXAMPLE.EUA",
    on_date=date(2027, 4, 30),
    as_of=utc(2027, 5, 1),
    scheme_id="EU_ETS",
    vintage=2027,
    minimum_verification="unverified",
)
assert ets_cal.is_operational_day(date(2027, 4, 30), operation="surrender")
```

## 9. Freight derivatives (synthetic weekly assessment fixings to cash settlement)

```python
freight_cutoff = utc(2027, 2, 5)
freight_fixings = fixing.generate_monthly_fixing_schedule(
    YearMonth(2027, 1),
    price_reference="ARGUS.FREIGHT_WEEKLY",
    frequency="pricing",
    as_of=freight_cutoff,
)
assert len(freight_fixings.fixings) == 5
freight_bank = CalendarDefinition(
    "BANK.FREIGHT.SYNTH",
    "Synthetic bank calendar",
    "business",
    "UTC",
    WeekMask.MON_FRI,
    (),
    (),
    (),
    date(2026, 1, 1),
    None,
    "1",
    CalendarProvenance("Synthetic fixture", published_at=known, status="confirmed"),
)
freight_history = CalendarVersionHistory(freight_bank.calendar_id).append_version(freight_bank, recorded_at=known)
freight_spec = cal.SettlementRuleSpec(
    "FREIGHT.FFA.SETTLEMENT",
    anchor_kind="final_fixing",
    payment_calendar_id=freight_bank.calendar_id,
    lag_rule=SettlementLagRule(offset=2),
)
freight_due = resolve_payment_date(
    freight_fixings,
    spec=freight_spec,
    payment_calendar=freight_history,
    as_of=freight_cutoff,
    recorded_as_of=freight_cutoff,
)
assert freight_due.due_date == date(2027, 2, 2)
```

## 10. Benchmark-linked physical contract (delivery, partial fixings and persisted settlement)

```python
phys_period = cal.parse_period("JAN27", convention="UK_GAS", reference_timestamp=known, as_of=known)
phys_delivery = cal.delivery_schedule(phys_period, product="BASELOAD")
phys_fixings = fixing.generate_monthly_fixing_schedule(
    YearMonth(2027, 1),
    price_reference="PLATTS.DATED_BRENT",
    frequency="pricing",
    as_of=utc(2027, 2, 5),
)
assert len(phys_fixings.fixings) == 21
phys_due = resolve_payment_date(
    phys_delivery,
    spec=cal.SettlementRuleSpec(
        "PHYS.CRUDE.PAY",
        anchor_kind="end_of_delivery_month",
        payment_calendar_id=freight_bank.calendar_id,
        lag_rule=SettlementLagRule(offset=2),
    ),
    payment_calendar=freight_history,
    as_of=utc(2027, 2, 5),
    recorded_as_of=utc(2027, 2, 5),
)
reloaded = loads(dumps(phys_due))
assert reloaded == phys_due and reloaded.due_date == date(2027, 2, 2)
```
