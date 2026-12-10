# Commodex

Commodity quantities, explicit assay conversions, and calendar engines for research and valuation workflows. Python 3.11?3.14 is supported.

```sh
python -m pip install .
python -m pip install ".[dev]"  # local correctness checks
```

Windows time-zone data ships as a runtime dependency. Optional external calendar backends are installed with `.[calendars]`; bundled calendar calculations do not require that extra.

## Supported scope

The [Calendar support table](src/commodex/core/calendar/reference_data/manifests/coverage.json) records convention IDs, activities, coverage dates, source evidence, verification status and limitations. It is the authority for supported reference data. Engine capability does not establish market verification. Bundled delivery conventions and assessment clocks are research fixtures; the ICE Brent expiry fixture verifies only its listed lifecycle dates. Unimplemented modules do not imply supported workflows.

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

```sh
python -m pytest -q
python -m pytest -q tests/core/units/test_packaging.py --run-release-install
```

Pull requests run Units and Calendar correctness. The Calendar release workflow runs mutation, performance, installed wheel/source checks and the existing requirement of **100% line and branch coverage in every Calendar source file**. Passing normal correctness tests does not close that release gate. The earlier million-observation workload measured approximately 76 seconds with tracing enabled locally; it remains a workload-specific baseline, not a general latency guarantee.

## Distribution status

No repository-wide licence grant has been established. Licence selection and corresponding package metadata remain pending before external distribution. Third-party reference fixtures retain their own source and licence notices.
