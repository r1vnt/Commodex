# Calendar V1 release policy

Commodex is provider agnostic. Official market datasets, live connections and commercial subscriptions are optional. Zero verified bundled schedules does not block software release. The gate reports `engineering_status` separately from `market_data_status`; `--market-data` selects the optional data evaluation. Actual distributed verification claims still require evidence and applicable redistribution rights. This scope supersedes acquisition milestones described in earlier audit notes.

Current priority is completing implementation, accurate documentation, reference acquisition/review and installed workflows. The retained strict coverage gate is the final phase. It has not been weakened, and this guide does not claim Calendar V1 sign-off.

Before external release, establish a candidate reference snapshot and scope, then collect evidence for normal Units/Calendar correctness, historical/public and recorded replay, product examples, source verification, safe persistence and clean wheel/source installation. Mandatory cases must be present and pass; skipped cases cannot substitute for acceptance evidence.

The final policy remains **100% statements and branches in every Calendar source file**. The named gate also checks acceptance criteria and production-source fixtures. See [calendar_v1_signoff.json](../../tests/calendar_v1_signoff.json), the [gate implementation](../../tests/calendar_v1_gate.py) and [testing commands](testing.md). Aggregate coverage is insufficient and ordinary correctness passing does not close this gate.

Release evidence must separately address critical mutations, performance baselines, static/security tooling and optional backend/platform combinations. Record exact commands, versions, skipped/unavailable checks and unresolved discrepancies rather than describing planned checks as passed. Live-source availability checks can be scheduled separately from deterministic offline correctness.

Market verification and distribution rights are additional conditions. A broad discovery catalogue cannot replace verified product/activity coverage. Source-checked fixtures remain limited to their actual cases. Software terms are currently proprietary/undecided, with no open-source grant; third-party source and dependency notices must be reviewed independently.

Archive the release report, candidate hashes, reference/source comparison evidence, rights decisions and installed-artifact results together. Any remaining failure or missing mandatory evidence keeps release status open. Post-release reference amendments should create a new reproducible snapshot rather than silently rewriting an earlier candidate.
