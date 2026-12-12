# Delivery intervals, timezones and quantities

The public route is `parse_period(..., convention=..., reference_timestamp=..., as_of=...)` followed by `delivery_schedule(period, product=...)`. The resolved period's information cut-off is authoritative. A conflicting override must not relabel a schedule resolved with later information.

Baseload, peak and custom profiles apply declared weekday, holiday and clock filters. Unknown products raise. A custom product needs an explicit delivery profile; a peak product needs a peak convention. An empty weekday filter is not interchangeable with an omitted filter: follow the constructor's validation policy.

Actual elapsed UTC intervals determine hourly quantities. A local day can contain 23, 24 or 25 hours. At constant 100 MW, those durations give 2,300, 2,400 and 2,500 MWh. Use `commodex.core.units` for dimensional conversion; retain electrical/thermal unit tags where required.

Gas labels follow the declared gas-day boundary and timezone. A quantity per contractual gas day requires its day-count basis; an hourly flow uses elapsed hours. `m3`, `m^3` and `m³` are physical-volume aliases. Standard and normal gas volumes retain separate reference conditions and cannot be substituted through a calendar conversion.

`delivery_periods` schedules and `physical.power_delivery.resolve_power_delivery()` schedules retain the contractual period for settlement. Choose the anchor explicitly: end of month, end of contractual period and last eligible delivery day can differ. Neither schedule supplies a payment convention automatically.

Use timezone-naive local clocks plus an IANA timezone for local boundaries. Select ambiguity and nonexistent-time policies explicitly in lower-level timezone APIs. A strict nonexistent-time policy raises; an explicitly selected shift policy changes the boundary. Persist timezone-data identity with curve-facing results.
