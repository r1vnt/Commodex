# Commodex

The units API lives at `commodex.core.units`, with optional interfaces at `commodex.core.units.advanced` and `commodex.core.units.experimental`. Run its CLI with `commodex-convert` or `python -m commodex.core.units`.

Commodity quantities, explicit assay conversions, and calendar engines for research and valuation workflows. Python 3.11 through 3.14 is declared supported.

```sh
python -m pip install .
python -m pip install ".[dev]"  # local correctness checks
```

Windows time-zone data ships as a runtime dependency. Optional external calendar backends are installed with `.[calendars]`; bundled calendar calculations do not require that extra.

See the [Calendar documentation](docs/calendar/index.md) for executable workflows, domain support, historical replay, offline reference capture and benchmark corrections.

## Supported scope

The [Calendar support table](src/commodex/core/calendar/reference_data/manifests/coverage.json) records bundled convention IDs, activities, coverage dates, source evidence, verification status and limitations. It describes bundled examples, not a restriction on user-supplied conforming data. Engine capability does not establish market verification. Bundled delivery conventions and assessment clocks are research fixtures; the ICE Brent expiry fixture verifies only its listed lifecycle dates. Users supply applicable conventions through the provider interfaces without modifying Commodex.

All public examples use `commodex.core.calendar` and explicit timestamps. The standalone [installed workflow example](tests/calendar_installed_smoke.py) runs these routes against an installed distribution outside the checkout:

| Workflow | Public route | Output |
| --- | --- | --- |
| Futures lifecycle | `resolve_pricing_period("M1", context=...)` then `get_contract_lifecycle(...)` | Explicit eligible contract and dated lifecycle |
| Power delivery | `parse_period(..., convention="UK_POWER", reference_timestamp=..., as_of=...)` then `delivery_schedule(...)` | Elapsed delivery hours; multiply MW by hours for MWh |
| Gas delivery | `parse_period(..., convention="UK_GAS", reference_timestamp=..., as_of=...)` then `delivery_schedule(...)` | Gas-day boundaries and elapsed hours |
| Fixing to payment | `generate_monthly_fixing_schedule(...)` then `resolve_payment_date(..., spec=..., payment_calendar=..., as_of=..., recorded_as_of=...)` | Named contractual rule, historical due date and audit sources |

`reference_timestamp` anchors relative tenors; `as_of` limits public information. Settlement replay additionally accepts `recorded_as_of` with a `CalendarVersionHistory` to constrain ingestion history. Use named `SettlementRuleSpec` or explicit contractual terms for payment calculations. Invoice and periodic-swap convenience functions require those terms.

Both `delivery_schedule()` and physical `resolve_power_delivery()` schedules retain the contractual period for settlement. Choose `end_of_delivery_month`, `end_of_delivery_period`, or `last_eligible_delivery_day` explicitly when they differ. Safe persistence uses `commodex.core.calendar.serialisation.dumps` and `loads`; the installed example checks due dates, both settlement cut-offs and provenance after reload.

## Validation and release

Commodex is a provider-agnostic infrastructure library. Official market datasets and commercial data subscriptions are not required for Calendar v1. Supply your own calendars through the documented [provider interface](docs/calendar/providers.md), strict JSON/CSV configuration or existing Python registries. Engineering correctness and optional distributed-data evidence have separate release statuses.

```sh
python -m pytest -q
python -m pytest -q tests/core/units/test_packaging.py --run-release-install
```

Pull requests run Units and Calendar correctness. Current work prioritises functional infrastructure, documentation and installed workflows. The retained **100% statement and branch coverage requirement in every Calendar source file** remains the final release phase. See [testing and release evidence](docs/calendar/testing.md) for the current limitations, workload-specific performance baselines and sign-off commands.

## Distribution status

Commodex is currently proprietary pending a final licensing/distribution decision. No open-source grant is made. See [software licence status](LICENSE_STATUS.md), [reference-data rights](DATA_LICENSE.md) and [third-party notices](THIRD_PARTY_NOTICES.md). External distribution terms and source-specific permissions remain pending.
