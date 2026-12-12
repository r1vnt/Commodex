# Timezones, DST and local boundaries

Use IANA zones for local market clocks and `UTCTimestamp` for absolute instants. The [timezones API](../../src/commodex/core/calendar/timezones.py) provides `is_nonexistent`, `is_ambiguous`, `localise`, `to_utc`, `from_utc`, `local_day_bounds`, `local_day_hours` and timezone snapshots. A fixed UTC offset does not model a zone's changing rules.

```python
from datetime import date, datetime
from commodex.core.calendar.timezones import local_day_hours, is_nonexistent, is_ambiguous

assert local_day_hours(date(2027, 3, 28), 'Europe/London') == 23
assert local_day_hours(date(2027, 10, 31), 'Europe/London') == 25
assert is_nonexistent(datetime(2027, 3, 28, 1, 30), 'Europe/London')
assert is_ambiguous(datetime(2027, 10, 31, 1, 30), 'Europe/London')
```

Ambiguous clocks need an earlier/later/raise policy; nonexistent clocks need an explicitly selected raise or shift policy. Defaults differ across low-level helpers and higher-level models. Session calendars are strict by default, while local-day helpers expose their own boundary policy. Do not assume a helper inherits another API's policy.

`local_day_bounds` measures the actual half-open UTC interval. Historical zones can have midnight changes, non-hour transitions and completely skipped dates. Gas days may start at another local clock and still require boundary-by-boundary conversion. Subtract UTC instants to obtain physical elapsed duration.

`timezone_data_version()` and `timezone_snapshot()` identify available rule data. Persist timezone identity with results and respect loader version validation. Windows declares `tzdata` as a runtime dependency. The supported-platform matrix must still verify actual installations; a developer machine's zone database is not evidence about every target platform.
