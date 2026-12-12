# Delivery period resolution and schedules

Use the public [delivery_periods API](../../src/commodex/core/calendar/delivery_periods.py): `parse_period` resolves contractual boundaries, and `delivery_schedule` materialises eligible delivery. Supply explicit `reference_timestamp` and `as_of`; a schedule cannot acquire a different information cut-off by changing its label afterward.

```python
from datetime import datetime, timezone
from commodex.core.calendar.delivery_periods import parse_period, delivery_schedule
from commodex.core.calendar.types import UTCTimestamp

known = UTCTimestamp(datetime(2026, 12, 11, tzinfo=timezone.utc))
period = parse_period('JAN27', convention='UK_POWER', reference_timestamp=known, as_of=known)
base = delivery_schedule(period, product='BASELOAD')
assert base.delivery_hours == 744
```

`UK_POWER` here is a synthetic London-midnight research convention. A matching label for another hub can have different boundaries, timezone and eligibility. Peakload needs a declared peak profile and appropriate holidays; custom products need an explicit profile. Unknown products raise rather than inheriting baseload hours.

Weekday and clock filters apply even to a full-day profile. Holidays influence only the calendar role to which they were bound. Do not substitute a calendar object for the requested tenor while composing context.

The returned schedule retains the contractual period for downstream settlement. The separate `physical.power_delivery.resolve_power_delivery()` route builds physical interval schedules with its own explicit conventions; settlement supports that schedule type through an adapter. Select end-of-month, period-end or last-eligible-day anchors explicitly when those differ. See [units integration](units_integration.md) for quantities and [settlement](settlement_calendars.md) for payment rules.
