# Assessment, publication and correction calendars

Assessment eligibility, observation time, publication time, pricing date and payment date are separate concepts. Calendars model timing and identity; assessment prices belong in market-data infrastructure.

`fixing_schedules.generate_monthly_fixing_schedule` accepts an `AssessmentSeriesSpec`, a series ID in `price_reference`, or `series_id` with an optional provider. All paths retain the series calendar, clock and provenance. Weekly series retain weekday eligibility. Bundled series are synthetic examples, not verified provider schedules.

Fixing schedules retain raw contractual weights. Explicit `total_weight` must equal their sum, including after persistence. Exclusion/renormalisation is an explicitly authorised valuation policy; it does not rewrite the original denominator. Summaries distinguish available, due but missing, and future observations.

Primary and fallback assessments share source-priority and conflict rules. Conflicting source values without precedence raise. Revisions are selected at the availability cut-off. Provider exceptions propagate. Legacy three-argument providers require `LegacyPricingObservationProviderAdapter`; an empty result means the provider actually returned no available data.

## Central registry

`benchmark_calendars.registry.BenchmarkRegistry` wraps an immutable ledger. `register()` returns a new snapshot. Assessment, publication and correction definitions have independent identities; benchmark definitions point to all three. Effective aliases share the assessment-date applicability and information cut-offs and must target canonical benchmarks. `unregister()` appends a superseding withdrawal and retains historical snapshots.

`get()`, `get_effective_version()`, `get_assessment_calendar()`, `get_publication_calendar()` and `get_correction_schedule()` return reference resolutions of applicable definitions. Capability methods return definitions and source evidence, not automatically materialised external provider calendars.

## Publication revisions

`benchmark_calendars.correction_schedules.CorrectionSchedule` takes a ledger and entity ID. Its `assessment_publication` records contain publication IDs/timestamps, revision number, original-publication timestamp, effective timestamp, correction-window bounds and predecessor links. They require exact assessment-date targets and contain no prices.

| Method | Result |
| --- | --- |
| `get_original_publication(day, as_of=...)` | Available revision-zero record |
| `get_publication_as_of(day, as_of=...)` | Ledger resolution at the information cut-off |
| `get_latest_publication(day, as_of=...)` | Latest available publication at an explicit cut-off |
| `get_revision_history(day, as_of=...)` | Available immutable records in revision order |
| `get_correction_deadline(day, as_of=...)` | Declared absolute deadline |
| `is_correction_window_open(day, at=..., as_of=...)` | Membership in the half-open correction window |

Pass `knowledge='system'` or `recorded_as_of` for ingestion replay. An old effective timestamp does not expose a subsequently published correction to an earlier backtest. Supersession and equal-priority conflicts use `ReferenceLedger`. Full synthetic records appear in [test_benchmark_notices.py](../../tests/core/calendar/test_benchmark_notices.py).
