# Contractual fixing schedules and partial observations

The [fixing_schedules facade](../../src/commodex/core/calendar/fixing_schedules.py) separates scheduled observations, observation availability and valuation summaries. A scheduled fixing retains scheduled/adjusted dates, observation and expected-publication timestamps, raw weights and optional price reference.

The following example uses the bundled synthetic Friday assessment model:

```python
from datetime import datetime, timezone
from commodex.core.calendar import fixing_schedules as fs
from commodex.core.calendar.types import YearMonth, UTCTimestamp

schedule = fs.generate_monthly_fixing_schedule(YearMonth(2027, 1),
    frequency='pricing', price_reference='ARGUS.FREIGHT_WEEKLY')
assert tuple(f.adjusted_date.day for f in schedule.fixings) == (1, 8, 15, 22, 29)
cutoff = UTCTimestamp(datetime(2027, 1, 15, 17, 31, tzinfo=timezone.utc))
summary = fs.partition_fixing_schedule_as_of(schedule, None, as_of=cutoff)
assert summary.available_count == 0
assert summary.due_count == 3
assert summary.scheduled_count == 2
```

The calendar alone cannot supply prices. A missing due assessment remains missing; future observations remain scheduled. Published/received availability and correction policy govern supplied observations. Primary and fallback sources share explicit source-priority/conflict rules. Provider exceptions propagate, and legacy provider signatures require the named adapter.

Holiday rolling retains the original scheduled date. Collision policy can preserve or combine observations according to the contract. Contractual weights and their total remain separate from authorised exclusion/renormalisation. Validate the original denominator before aggregating partially fixed value.

Use `generate_settlement_fixing_schedule` for explicit exchange-settlement schedules, and arithmetic/weighted builders for the declared averaging methodology. The [benchmark guide](benchmark_calendars.md) covers registry definitions and publication-revision identities. The [quickstart](quickstart.md) carries a monthly schedule into an explicit payment rule and serialises the result.
