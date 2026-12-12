# Contract listing cycles

The public [contract_cycles facade](../../src/commodex/core/calendar/contract_cycles.py) exposes `ContractCycle`, `ContractCycleRegistry`, `ContractListing`, generation/selection functions and historical listing events. Use an explicit cycle and start/reference date for generation; do not assume every product lists all calendar months.

Cycle rules can describe consecutive, eligible-month, quarterly, seasonal, serial, deferred, hybrid and explicit listings. Suspension, exclusion, delisting and maturity limits are separate restrictions. `generate_contract_months` and `generate_contract_tenors` generate the configured domain; `build_contract_chain` carries listing identities and metadata into a chain.

Selection functions such as `get_front_contract`, `get_nth_contract`, `get_next_eligible_contract` and `get_eligible_contracts` operate on declared eligibility. Distinguish listed, active, expired and projected contracts. A monthly tenor's existence does not establish that the product was listed or tradable at a historical decision time.

`ListingLedger`, `reconstruct_contract_chain` and the `*_as_of` queries support listing history. Retain effective and information timestamps rather than overwriting a chain when new listings arrive. Use a matching product/cycle version and explicit selection policy.

The [quickstart](quickstart.md) passes a synthetic chain into `PricingPeriodContext` before resolving `M1`. This is the forward-curve integration point: resolve the relative contract from eligible listings, then obtain that contract's lifecycle and delivery period. Parsing a label alone cannot replace listing history. See [prompt dates](prompt_dates.md) for the separate prompt-notation and LME-style generation surfaces.
