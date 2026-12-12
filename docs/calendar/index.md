# Calendar documentation

Calendar v1 is provider agnostic. Start with [user-supplied data providers](providers.md) for JSON/CSV files, custom providers, snapshots and override precedence. Official market datasets are optional; engineering release criteria remain mandatory.

Commodex supplies calendar engines and domain interpreters for commodity research and valuation. Market support depends on the exact convention, activity, dates and evidence in the [support manifest](../../src/commodex/core/calendar/reference_data/manifests/coverage.json). A discoverable venue or a working template does not establish a verified market schedule.

Start with the [executable quickstart](quickstart.md) for relative contracts, lifecycle dates, power, gas and fixing-to-payment. The [architecture](architecture.md) explains the shared engines and historical inputs.

| Topic | Guide |
| --- | --- |
| Product support and expansion tiers | [Supported markets and products](supported_markets.md) |
| Business-day rules, sessions, expiry, prompts and rolling | [Contract and session conventions](contract_workflows.md) |
| Physical, environmental and organised markets | [Domain calendars](domain_calendars.md) |
| Delivery quantities and DST | [Delivery and units](delivery_and_units.md) |
| Assessment calendars and corrections | [Benchmark calendars](benchmark_calendars.md) |
| Payment conventions and anchors | [Settlement](settlement_calendars.md) |
| Public information and ingestion replay | [Historical calendars](historical_calendars.md) |
| Acquisition, provenance and verification | [Reference data](reference_data.md) |
| Notices and optional calendar backends | [Adapters](adapters.md) |
| Persistence and timezone identity | [Reproducibility](reproducibility.md) |
| Correctness, performance and final sign-off | [Testing](testing.md) |
| Current gaps and distribution conditions | [Limitations](limitations.md) |

## Detailed workflow guides

| Workflow | Guides |
| --- | --- |
| Supported scope | [Products](supported_products.md), [market tiers](supported_markets.md) |
| Named market examples | [Ten-example status and actual evidence](market_examples.md) |
| Eligibility and clocks | [Business-day conventions](business_day_conventions.md), [trading sessions](trading_sessions.md), [timezones and DST](timezones_and_dst.md) |
| Futures and prompts | [Contract cycles](contract_cycles.md), [expiry rules](expiry_rules.md), [prompt dates](prompt_dates.md), [rolling conventions](rolling_conventions.md) |
| Curve-facing periods | [Pricing periods](pricing_periods.md), [delivery periods](delivery_periods.md), [fixing schedules](fixing_schedules.md), [units integration](units_integration.md) |
| Domain operations | [Physical markets](physical_markets.md), [environmental markets](environmental_markets.md), [organised markets](organised_markets.md) |
| Evidence and final sign-off | [Verification](verification.md), [performance](performance.md), [release policy](release_policy.md) |

Software rights remain reserved pending a distribution decision; no open-source grant is provided. See [licence status](../../LICENSE_STATUS.md), [data rights](../../DATA_LICENSE.md) and [third-party notices](../../THIRD_PARTY_NOTICES.md).
