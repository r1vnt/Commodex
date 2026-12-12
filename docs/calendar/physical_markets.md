# Physical market operations

[physical_markets.base](../../src/commodex/core/calendar/physical_markets/base.py) supplies `PhysicalMarketRegistry`, `PhysicalMarketConvention`, `PhysicalMarketCalendar`, events, windows and schedules. Registries pin caller-supplied `ReferenceLedger` records and named calendar/history snapshots. Registration returns a new registry; later mutations of an external calendar mapping must not rewrite an existing resolution.

Family modules such as `energy`, `agriculture`, `metals`, `procurement` and `auction_markets` constrain operation vocabulary through `SUPPORTED_OPERATIONS`. Call their `get_calendar(registry, market_id, on_date=..., as_of=..., ...)` functions with correctly scoped records. Default minimum verification is stricter than the explicitly unverified research fixtures used in tests.

Operational records declare `category='operational_market'`, calendar-date applicability and a canonical `rule_id`. Their payload identifies family, market, commodity, location, timezone, domain and supported operations. Each operation declares a supported rule kind and required parameters. Window/day rules need explicit weekdays or a named calendar; business-day deadlines need a named calendar.

| Query | Use |
| --- | --- |
| `is_operational_day(..., operation=...)` | Check eligibility for one activity |
| `get_delivery_window` / `get_inspection_window` | Resolve the relevant local operational window |
| `get_nomination_deadline` | Resolve a supplied deadline rule |
| `get_next_eligible_delivery(..., max_days=...)` | Search within an explicit bound |
| `generate_schedule(..., operation=..., max_days=...)` | Materialise a bounded half-open range |

Supply public and recorded cut-offs for replay. Named calendar histories must receive both; a static calendar is not an ingestion history. Returned events retain convention/source resolution. There is no universal loading window, harvest season, terminal calendar or negotiated payment term. Complete synthetic records and historical-calendar cases appear in [operational domain tests](../../tests/core/calendar/test_operational_market_domains.py).
