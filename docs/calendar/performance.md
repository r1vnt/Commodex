# Calendar performance evidence

Benchmark a named workload and measurement mode. A fast weekday lookup does not measure historical schema validation, fixing-source precedence or interval materialisation. Cold imports, cache creation, warm lookup and full replay should be reported separately.

| Recorded workload | Local observation | Interpretation |
| --- | --- | --- |
| Million-observation batch with tracing | Approximately 76 seconds | Baseline for that batch and tracing mode |
| Fixing strip: 3,650 dates, 3 sources, 2 revisions/date | Approximately 0.155 seconds for resolution | Tests grouped revision selection; excludes provider/network acquisition |

These are development observations, not cross-platform latency guarantees. The [fixing regression](../../tests/core/calendar/test_fixing_review_regressions.py) asserts selected latest/prioritised prices as well as bounded runtime. The [release resilience tests](../../tests/core/calendar/test_v1_release_resilience.py) exercise separate scale and mutation workloads.

Record Python/dependency versions, machine, timezone data, reference snapshot, row counts, output cardinality and tracing settings. Compare equivalent workloads before treating a change as a regression. Memory peaks and bounded materialisation matter alongside elapsed time; streaming and materialised APIs should be compared with their different outputs acknowledged.

Prioritise actual curve dependencies: registry resolution, business-day adjustment, expiry graphs, long fixing strips, hourly/quarter-hourly delivery, overlapping period aggregation and persistence. Cache identity must include effective/reference versions and all relevant information cut-offs; stale answers are not a performance improvement.

The roadmap's proposed microsecond/millisecond budgets remain targets until measured under a declared environment. Performance checks belong with correctness and source evidence, with broader release evidence collected in the final phase described in [release policy](release_policy.md).
