# Correctness, performance and final sign-off

Run normal correctness checks from the repository:

```sh
python -m pip install ".[dev]"
python -m pytest tests/core/units tests/core/calendar -q
```

Current work prioritises functional infrastructure, reference evidence, documentation and distribution checks. The unchanged strict release gate is the final phase.

## Correctness and installed workflows

Historical cases need both public and ingestion cut-offs, explicit contract/date scope, expected values and source evidence. Skipped mandatory acceptance cases do not count as passed sign-off evidence. The [installed smoke](../../tests/calendar_installed_smoke.py) covers relative contracts, lifecycle, power/gas hours and fixing-to-payment persistence.

```sh
python -m build
python -m twine check dist/*
python -m pytest tests/core/units/test_packaging.py --run-release-install -q
```

The development extra includes `twine`. Validate both wheel and source distribution outside the checkout, packaged JSON and the required Python/platform matrix. Windows smoke checks should rely on the package's declared timezone dependency rather than a separate CI-only install.

The roadmap includes Ruff, strict typing, dead-code/complexity review and dependency auditing. These remain checks to collect; this guide does not claim they all currently pass. Live-source checks should remain separate from deterministic offline correctness, while unresolved authoritative data discrepancies block an official reference-data release.

## Performance and mutations

The existing million-observation batch workload measured about 76 seconds locally with tracing enabled. The separate fixing-strip regression uses 3,650 dates, three sources and two revisions per date; one local resolver run measured about 0.155 seconds. These measure different paths and are workload-specific observations, not latency guarantees.

Measure cold/warm registry and cache behaviour, date/expiry calculation, interval generation and persistence separately. Record machine, Python/backend versions, workload and tracing settings. Roadmap performance budgets are proposed targets, not measured guarantees. Keep seeded mutation evidence alongside independent expected values and property tests.

## Final release phase

The retained gate requires **100% statements and branches in every Calendar source file**. The reported development diagnostic measured 87.036% statements and 71.234% branches, with 1,575 passed and 4 skipped. New modules are still integrating: these are development observations, not a final-candidate certification. Regenerate evidence at final sign-off; the gate remains open.

```sh
python -m pytest tests/core/calendar --junitxml=artifacts/calendar-junit.xml --cov=commodex.core.calendar --cov-branch --cov-report=term-missing --cov-report=json:artifacts/calendar-coverage.json
python -m tests.calendar_v1_gate --junit artifacts/calendar-junit.xml --coverage artifacts/calendar-coverage.json --output artifacts/calendar-v1-report.json
```

Named acceptance criteria are in [calendar_v1_signoff.json](../../tests/calendar_v1_signoff.json), including settlement anchors, replay, identity and persistence. Passing ordinary correctness tests alone does not close that gate.
