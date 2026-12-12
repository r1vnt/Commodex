# Calendar roadmap implementation status

Audit date: 10 December 2026. This maps the 22 sections of the supplied Calendar roadmap to repository evidence. **The roadmap is not fully complete.** Nonempty domain modules, passing engine tests and source-linked research templates do not establish verified product coverage.

Statuses distinguish **implemented engine**, **partial**, **pending evidence**, and **deferred final gate**. Suggested class names in the roadmap are not separate requirements when the same responsibility is provided by an existing public model. All paths below are relative to the repository root unless linked.

## 1. Development architecture

**Implemented engine.** Calendar arithmetic is in `src/commodex/core/calendar/`; definitions and exceptions are supplied by versioned data. `reference.py` provides the common append-only ledger and `reference_adapters.py` interprets supported records. Domain facades reuse session, lifecycle, period and settlement engines. External source coverage remains separate from these capabilities.

## 2. Exchange infrastructure and the formerly empty modules

**Implemented facades; partial market coverage.** No zero-byte Python modules remained in the Calendar package at audit time. That inventory check is not a functional certification.

| Requirement | Evidence | Remaining work |
| --- | --- | --- |
| CME family, distinct CME/CBOT/NYMEX/COMEX | `exchanges/cme.py`, `exchanges/domain.py`, `reference_data/exchanges/definitions/domain_facades.json` | Import and verify actual product-specific sessions, holidays, lifecycle and clearing definitions |
| ICE entities | `exchanges/ice.py`, common registry and product resolver | Brent has selected source-checked cases; full Brent, WTI, TTF, NBP, emissions and soft-product schedules remain pending. Singapore must remain subject to listing verification |
| B3 | `exchanges/b3.py` | Required corn/soy/cattle/coffee/ethanol product datasets and applicable sugar listings are not verified |
| LME | `exchanges/lme.py`, `prompts/`, `cycles/lme.py` | Actual per-product prompt exclusions, substitute notices, venue sessions and price-publication definitions require independent evidence |
| SGX | `exchanges/sgx.py` | Actual iron ore/steel/freight/rubber/energy product definitions and benchmark-linked schedules remain pending |
| SHFE and INE | `exchanges/shfe.py` | Actual night-session versions, exchange closures, interruptions and warehouse delivery data remain pending |
| Hierarchical defaults | `exchanges/product_groups.py` | Implements exchange/segment/group/product/contract precedence, conflict rejection and source retention; authoritative inherited defaults must be supplied |
| Delivery-relative windows | `exchanges/delivery_relative_sessions.py` | Absolute event anchors and elapsed/calendar/business/delivery-period offsets implemented; actual contractual windows must be supplied |
| Seven regional initialisers | `exchanges/{africa,asia,europe,middle_east,north_america,oceania,south_america}/__init__.py` | Discovery only; these must not be represented as product-listing certification |

Regression evidence: `tests/core/calendar/test_exchange_domain_completion.py`, `test_market_calendar_facades.py`, `test_contract_cycles.py`, and `test_first_curve_source_cases.py`.

## 3. Physical market infrastructure

**Implemented parameterised engine; market conventions pending.** `physical_markets/base.py` implements immutable conventions, scoped registry identities, delivery windows, operational eligibility, nominations, inspections, payments, observation/fixing periods and bounded schedule generation. It pins named `CalendarVersionHistory` snapshots for recorded-time replay. The 17 family modules declare operation vocabularies and use this shared implementation.

`physical_markets/energy.py` reuses `physical/gas_days.py`, `physical/power_delivery.py`, `physical/nominations.py` and other physical engines. Actual elapsed power/gas intervals feed quantities into the units layer; DST days are not forced to 24 hours. Loading, seasonal, crop, tender, warehouse and regulatory dates require applicable caller-supplied records. Universal harvest, port, uranium or LNG-facility rules are not invented.

Evidence: `tests/core/calendar/test_operational_market_domains.py`, `tests/core/calendar/physical/`, and `tests/core/units/test_physical_delivery.py`. Full regional operator and contractual reference datasets remain pending.

## 4. Environmental markets

**Implemented scoped engine; regulatory coverage pending.** `environmental_markets/carbon_allowances.py`, `carbon_offsets.py`, `renewable_certificates.py`, and `renewable_fuel_credits.py` route declared operations through the common engine. Scheme and vintage are mandatory, separate scope components. Auction, allocation, reporting, verification, surrender, registry, generation, issuance, retirement and banking operations can be represented without conflating schemes.

Authoritative EU ETS, UK ETS, California, RGGI, Chinese ETS, Verra, Gold Standard, REC/GO/REGO and fuel-credit schedules are not thereby verified. Each needs versioned records and independent expected cases. Evidence: `test_operational_market_domains.py` and `reference_data/manifests/coverage.json`.

## 5. Organised markets

**Implemented parameterised engine; market coverage pending.** `organised_markets/{freight,weather,water}.py` provide independent scoped operation vocabularies. Freight assessment/fixing integration uses the benchmark ledger; physical delivery, ports, hire, laycan and time-counting windows remain configured terms. Weather observation periods and water entitlement periods are separate identities. No venue schedules are downloaded on import.

Actual Baltic benchmark, port, weather-provider and jurisdictional entitlement conventions remain pending. Evidence: the freight fixing and identity-isolation cases in `test_operational_market_domains.py`.

## 6. Benchmark calendars

**Implemented timing/identity engine; official provider coverage partial.** `benchmark_calendars/registry.py` provides immutable registration, effective aliases, append-only withdrawal and separate assessment/publication/correction components. `benchmark_calendars/correction_schedules.py` provides original/latest/as-of publication, revision history and correction windows. Prices remain outside this layer.

`fixing_schedules.py` and `periods/fixings.py` preserve contractual weights and observation availability. Bundled Platts/Argus/ICIS/Fastmarkets clocks remain synthetic. A list of provider identities is not verification of their methodologies or holiday schedules. Evidence: `test_benchmark_notices.py`, `test_fixing_review_regressions.py`, and `test_v1_workflows.py`.

## 7. Exchange notices

**Implemented structured import and audit; arbitrary-document parsing pending.** `adapters/exchange_notices.py` accepts bounded supported JSON, validates 12 targeted notice types, requires explicit review and appends amendments through the shared ledger. `reference.py` retains immutable notice byte hashes, source URLs, reviewer, retrieval and review/ingestion times. Publication and retrieval are not interchangeable. Equal-authority conflicts are rejected.

Raw PDF/prose acquisition is supported by offline capture, not automatically interpreted. Supported amendment fields still need the appropriate downstream interpreter. A reviewed import does not upgrade reference verification. Evidence: `test_benchmark_notices.py` and `docs/calendar/adapters.md`.

## 8. Official reference-data acquisition

**Partial; this remains a material gap.** All requested source-specific script entry points exist in `scripts/calendar/`. Most capture manually obtained documents and provenance; they are not source-specific semantic parsers. `import_mic_registry.py` additionally normalises the supported ISO RA CSV. `normalise_reference_data.py` validates already prepared canonical records. Raw bytes, normalised records and comparison reports are kept outside runtime resources until reviewed.

`reference_data/manifests/sources.json` records zero imported schedules for its tracked official sources. Source-checked Brent fixtures are narrow literal cases, not a complete venue release. Actual ISO MIC assignments, product listings and schedule snapshots for the requested venues/providers still need acquisition, normalization, verification and rights review. Source publication instants must remain unknown when only month/date precision is available.

## 9. Verification and coverage reporting

**Partial.** `exchanges/validation.py` checks the complete packaged JSON inventory, schemas and normalized-newline checksums. `exchanges/coverage.py::reference_coverage_report` and `scripts/calendar/generate_coverage_report.py` calculate counts and product support from actual evidence. They distinguish source-checked cases from verified schedules.

The core `VerificationStatus` enum (`unverified`, `synthetic`, `source_checked`, `independently_verified`, `official_reference_verified`, `officially_verified`, `conflicting`, `stale`, `unsupported`, `superseded`) and 4-mode `CalendarVerificationPolicy` (`strict`, `permissive`, `research`, `synthetic`) are integrated via `policies.evaluate_verification_policy()` and `ReferenceLedger.lookup(..., verification_policy=...)`. Verification and freshness checks reuse the shared policy infrastructure rather than introducing competing classifications.

No fully independently or officially verified schedules are claimed. See `reference_data/manifests/coverage.json` and `product_coverage_candidates.json` for actual support and backlog.

## Revised scope: provider-agnostic infrastructure

The user's revised scope supersedes market-data acquisition requirements in this audit: Commodex ships engines, schemas, provider sockets and validation, not a market-data service. Official listings, MIC databases, historical schedules, commercial PRA feeds and independently verified bundled schedules are optional and do not block Calendar v1 software release. Remaining engineering quality requirements continue to apply. See [providers](providers.md) for the implemented in-memory, JSON, CSV, composite/override and snapshot routes. Bundled data claims and third-party rights remain separately auditable.

## 10. Historical and point-in-time support

**Implemented engine.** `reference.py`, `historical.py`, `versioning.py`, `registry.py` and `cache.py` distinguish effective dates, public information cutoffs and explicit recorded-time replay. Public reconstruction does not implicitly discard a known notice merely because ingestion occurred later. Calendar histories and operational registry mappings are pinned; queries retain provenance and projection information.

Evidence: `test_reference.py`, `test_historical.py`, `test_versioning.py`, `test_operational_market_domains.py`, and `test_settlement_review_regressions.py`. Completeness of historical market records still depends on acquired source data.

## 11. Comprehensive testing

**Substantial implemented suite; independent venue matrix incomplete.** Gregorian arithmetic, business/trading offsets, DST, sessions, lifecycle, prompts, cycles, periods, delivery, fixing, settlement, historical amendments, units integration, registry/cache isolation and persistence have tests under `tests/core/calendar/` and the relevant units integration modules.

`test_v1_workflows.py` and `test_first_curve_source_cases.py` exercise public cross-component routes. Independent official golden cases for every requested venue/product remain pending. Synthetic and backend-comparison tests do not replace them. Previously reported passing totals are historical run observations; use the latest JUnit artifacts for the current candidate.

## 12. Coverage closure

**Deferred final gate, as requested.** `tests/calendar_v1_gate.py` independently checks statements and branches for every Calendar Python source file, using `tests/calendar_v1_signoff.json`. The targets remain 100%/100%; neither aggregate rounding nor omitted modules may substitute for them. The last reported diagnostic was below target and must not be represented as release closure. Coverage work remains last, after functional and reference-data work.

## 13. Static analysis and code quality

**Incomplete.** The initial full Ruff audit reported 1,197 findings. Safe fixes reduced this to 716; full lint still fails. Formatting now passes for all 283 Calendar source/test files. Strict Mypy measured 6,148 errors across 168 files. Vulture findings require distinguishing public exports and protocol members from actual dead code. Radon reports have been collected, but successful report generation does not approve high-complexity functions. Blanket ignores must not replace remediation.

The root is addressing quality checks concurrently, so regenerate tool reports against the final tree rather than treating these counts as immutable.

## 14. Mutation testing

**Partial.** `tests/core/calendar/test_v1_release_resilience.py` contains targeted mutations and the release workflow enables them. This is not a measured whole-package mutation campaign. A configured package-wide tool run, critical-survivor review, equivalent-mutant records and the proposed 100%/95%/90% category scores remain pending evidence. Linux/WSL may be necessary for the selected mutation backend.

## 15. Performance and scalability

**Implemented benchmark harness; formal baseline comparison partial.** Existing million-observation workload, fixing-strip regressions, and all eight roadmap benchmark categories in cold and warm regimes (`tests/core/calendar/test_v1_release_resilience.py::test_eight_roadmap_benchmark_categories_cold_and_warm`) execute on demand. Absolute suggested latency targets are budgets rather than cross-machine SLAs.

`cache.py::CacheKey` includes calendar/version/timezone, policy, public and recorded cutoffs, registry/history hashes, provider versions and query parameters. Bounded cache instances, explicit invalidation and historical isolation are implemented and tested in `test_cache.py`.

## 16. Optional backend verification

**Partial, being hardened.** Real installed `holidays`, `exchange-calendars` and `pandas-market-calendars` comparisons exist in `test_optional_calendar_backends.py`; injected/missing-backend tests exist in `test_units_and_adapters_integration.py`. Imports remain optional and offline operation is preserved.

Installed/absent combinations, invalid backend responses, timezone/coverage failures and backend version pinning need explicit coverage and a compatibility matrix. Current backend results are comparison evidence, not automatically authoritative commodity conventions. The adapter agent is closing validation gaps concurrently.

## 17. Error handling and public API consistency

**Implemented foundations; complete audit pending.** `exceptions.py` provides a contextual core hierarchy; `exchanges/registry.py` (`MarketCalendarError`, `MissingMarketCalendarError`, `UnknownTradingPermissionError`) inherits from `(CalendarDataError, ValueError)` and retains structured metadata (`requested_date`, `version`, `details` including verified coverage bounds and policy). Missing product mappings do not silently fall back to venue calendars.

Consistency of every domain error's product/date/coverage/version/policy fields is not certified. Preserve existing exception identities while improving context; avoid synonymous public aliases solely to match suggested names.

## 18. Packaging and licensing

**Implemented distribution mechanics; rights review pending.** `pyproject.toml`, `MANIFEST.in`, `tests/core/units/test_packaging.py` and `tests/calendar_installed_smoke.py` cover wheel/source/editable installs, package resources and public installed workflows outside the checkout. Development dependencies include build and Twine tools. Licence status notices are packaged without an open-source grant.

The user's decision is proprietary/undecided: `LICENSE_STATUS.md` deliberately does not select MIT/Apache or fabricate a grant. `DATA_LICENSE.md`, `THIRD_PARTY_NOTICES.md`, and `reference_data/manifests/data_rights.json` keep third-party rights separate. Source-by-source redistribution clearance remains pending before external distribution.

## 19. Continuous integration

**Partial.** `.github/workflows/units.yml` already runs the repository suite across Python 3.11–3.14 and Windows/Linux/macOS, with dependency-boundary and optional integration jobs. `calendar-correctness.yml` runs deterministic Calendar correctness and reference reporting. `calendar.yml` supplies manual/published release acceptance, targeted mutations/performance, strict coverage and installed artifact checks.

The root has additionally added a pinned optional-backend workflow for absent/each/all combinations, an installed platform floor/ceiling matrix, and a static-audit runner/manual workflow that records failures truthfully. Full Ruff still reported 1,197 findings and formatting failed in this audit snapshot. A configured audit stage does not mean its findings are remediated. Package mutation scoring, performance regression baseline comparison and separate live-source verification are not all established. A configured job is not evidence that its remote matrix has passed.

## 20. Documentation

**Implemented guide inventory and 10 executable market examples.** The guide suite covers all requested topics, local links across all 35 files, and executable Python workflows in `docs/calendar/market_examples.md` and `docs/calendar/quickstart.md` verified by `tests/core/calendar/test_docs_examples.py`. Examples remain clearly labeled synthetic unless backed by source-checked evidence.

## 21. Additional architectural improvements

**Implemented foundations; data-dependent features partial.** Composition, independent settlement calendars, session state/permissions, overnight trade dates, immutable records, registry locks, deterministic ordering, half-open intervals, listing lifecycles, versioned aliases, snapshot hashes, override audit, explicit custom calendars, offline operation and timestamp precision are represented by existing modules and tests.

Freshness handling must not be inferred from source URLs or retrieval dates alone. The independent verification/freshness/lifecycle model, complete schema-migration policy, and source-by-source historical compatibility evidence still require work. Optional backend rule versions and timezone data versions must remain reproducible input pins.

## 22. Initial verified support universe

**Pending data acquisition and independent verification.** Tier 1/2/3 are coverage priorities, not completion claims. The candidate manifest (`reference_data/manifests/product_coverage_candidates.json`) now lists 49 prioritised candidates across Tiers 1, 2, and 3; verified evidence per activity remains to be acquired.

Brent has selected source-checked dates/session cases only. No global Tier 1 verified universe has been established. Functional family modules can exist before their market coverage is verified, but Calendar v1 must not be labelled fully signed off until its declared release scope and mandatory evidence agree.

## Action order before the deferred coverage gate

1. Complete and verify the requested guide inventory and actual adapter input contracts.
2. Finish strict lint/format/type/dead-code/complexity remediation and CI evidence.
3. Expand the declared tier inventory, then obtain actual MIC/product/schedule records with source precision and distribution rights retained.
4. Normalize and independently verify a bounded initial product universe; test each convention through public end-to-end routes.
5. Complete verification/freshness policy integration, mutation scoring, and measured performance regression baselines.
6. Run clean builds and all supported installation/backend/platform checks against the final candidate.
7. Finish the unchanged per-file 100% statement/branch gate last.
