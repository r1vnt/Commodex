# Product capabilities and evidence

Use the [support manifest](../../src/commodex/core/calendar/reference_data/manifests/coverage.json) to decide whether a particular convention, activity and contract date is supported by evidence. The [market guide](supported_markets.md) lists acquisition tiers. A product family, exchange module or available parser is architectural support; none independently establishes a verified listing.

| Product workflow | Required inputs | Current bundled evidence boundary |
| --- | --- | --- |
| Oil futures lifecycle | Eligible listings, venue/product definition, expiry/notice rules and historical holiday basis | Brent literal date cases are source-checked for named months; full venue schedules remain separate |
| Power delivery | Timezone, contractual boundary, resolution, load profile and holiday basis | Named UK/European/US profiles are synthetic research conventions |
| Gas delivery | Hub/operator boundary, timezone, gas-day labels and nomination rules | Named gas profiles illustrate boundaries; shipper and pipeline terms need evidence |
| Benchmark-linked contracts | Assessment calendar, observation/publication clocks, corrections, weights and payment rule | Bundled provider series are synthetic clocks and weekdays |
| Physical operations | Market/location scope and versioned operational rules | Caller-supplied rules; no universal harvest, port or inspection schedule |
| Environmental instruments | Scheme, vintage, operation and applicable regulatory version | Framework support does not verify a compliance programme |

For a curve node, record the selected convention and contract identity, activity, coverage range, reference timestamp, public/system cut-offs and source resolution. A source-checked expiry date cannot certify the delivery shape or payment calendar for that node.

Product-specific records take precedence only under the explicitly configured resolution rules. Conflicting records at the same precedence level must be resolved with evidence or rejected. Do not replace missing product conventions with a generic calendar silently. For executable public routes, use the [quickstart](quickstart.md).
