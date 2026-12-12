# Shared calendar architecture

Engines calculate dates and intervals. Versioned reference records supply contractual parameters. Domain modules interpret those parameters and retain their source resolution. Offline adapters capture external evidence; tests check calculations against explicit expected results.

| Layer | Responsibility | Public modules |
| --- | --- | --- |
| Date and time | Eligibility, adjustment, local clocks, intervals | `business_days`, `adjustments`, `timezones`, `types` |
| Contract | Listed tenors, lifecycle dependencies, prompts and rolling | `contract_cycles`, `contract_dates`, `expiry_rules`, `prompts`, `rolling` |
| Period | Pricing/delivery periods, eligible intervals and fixings | `pricing_periods`, `delivery_periods`, `fixing_schedules` |
| Operations | Supplied physical and regulatory rules | `physical_markets`, `environmental_markets`, `organised_markets` |
| Evidence | Applicability, public information, replay and precedence | `reference`, `historical`, `versioning` |
| Interchange | Bounded persistence and optional external formats | `serialisation`, `adapters` |

`ReferenceLedger` is immutable and append-only. `lookup()` selects by the record's declared date basis, public cut-off and optional ingestion cut-off. Explicit targets and priority govern overrides. Equal-priority conflicting fields fail; retrieval time does not establish precedence. A field patch preserves unaffected base fields.

Exchange and commodity modules use these engines. They do not establish independent expiry, DST, settlement or holiday algorithms. Operational registries retain market, commodity, location and, for environmental products, scheme and vintage scope.

Most validity ranges and generated intervals are half-open: the start is included and the end is excluded. Do not infer a local day from the UTC calendar date. Keep date-only events separate from absolute timestamps until a contractual timezone and clock are known.
