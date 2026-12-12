# Business-day conventions

The [business-day API](../../src/commodex/core/calendar/business_days.py) separates eligibility, adjustment and displacement. Supply a calendar for the activity being calculated; trading and payment calendars often differ.

| Operation | API | Meaning |
| --- | --- | --- |
| Test eligibility | `is_business_day` | Evaluate the supplied weekmask, holidays and exceptions |
| Roll a date | `adjust_business_day` | Apply following, preceding, modified-following or another declared convention |
| Count an offset | `add_business_days` | Move by eligible days using explicit anchor/zero policies |
| Count a range | `business_days_between` | Count with explicit endpoint inclusion choices |
| Explain eligibility | `explain_business_day` | Return classification and available evidence |

This static example deliberately declares no holidays:

```python
from datetime import date
from commodex.core.calendar.business_days import BusinessDayCalendar, adjust_business_day, add_business_days

calendar = BusinessDayCalendar()
sunday = date(2027, 1, 31)
assert adjust_business_day(sunday, 'following', calendar) == date(2027, 2, 1)
assert adjust_business_day(sunday, 'modified_following', calendar) == date(2027, 1, 29)
assert add_business_days(date(2027, 1, 29), 1, calendar) == date(2027, 2, 1)
```

`add_business_days` counts strictly beyond the anchor by default. Its `anchor_treatment` can retain/count, adjust first or reject a closed anchor. Zero offsets use the separate `zero_policy`; rolling first and then counting can differ from counting directly. Range endpoints also require attention: do not assume both endpoints are included.

Named/versioned calendars require appropriate historical binding. Keep the amendment report and [information cut-offs](historical_calendars.md). Search bounds prevent an invalid or permanently closed calendar from producing an unbounded search. A static weekmask expresses an assumption, not a verified bank-holiday history.
