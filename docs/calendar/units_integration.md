# Calendar-to-quantity integration

Calendars determine eligible elapsed intervals and contractual day counts. `commodex.core.units` performs dimensional conversion. Keep the choice of denominator explicit: power per elapsed hour, gas per contractual day, and tonnes per defined month use different measures.

```python
from decimal import Decimal
from commodex.core.calendar.timezones import local_day_hours
from commodex.core.units import Q_
from datetime import date

hours = Decimal(str(local_day_hours(date(2027, 3, 28), 'Europe/London')))
power = (Q_(Decimal(100), 'MW_e') * Q_(hours, 'hour')).to('MWh_e')
assert power.magnitude == 2300
volume = (Q_(Decimal(100), 'm3/hour') * Q_(hours, 'hour')).to('m^3')
assert volume.magnitude == 2300
```

This example declares an hourly physical-volume flow. It does not define a gas quantity per contractual gas day. The bare `m3`, `m^3` and `m³` aliases represent physical volume; standard and normal gas volumes retain their reference conditions. Calendar duration cannot replace pressure, temperature, composition or reference-condition conversion.

For shaped delivery, use the schedule's eligible hours instead of nominal calendar duration. Peak MW multiplied by baseload hours overstates energy. Likewise, a weekday-only operating month cannot inherit every day in the nominal month.

The [quickstart](quickstart.md) converts a quarterly power schedule into MWh and checks gas hours. Retain both the calendar/convention versions and unit semantics with downstream quantities. A correct unit expression can still be commercially wrong if its calendar denominator or delivery shape is wrong. See [delivery periods](delivery_periods.md) and [fixing weights](fixing_schedules.md) for these distinct contractual measures.
